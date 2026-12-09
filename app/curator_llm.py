"""The two model calls of the curator (app/curator.py): grouping saves into topics, and writing a topic note.

Saves are numbered 1..N in the prompt instead of sent as UUIDs: short numbers are cheaper and the model
copies them reliably. Every answer is checked here before anything is stored, the same way
app/relevance.py cleans project names: unknown numbers are dropped, a save goes to one topic only,
and a new topic needs at least CURATOR_MIN_SAVES saves.

Why the model groups and not the embeddings: on the demo data no distance threshold on the local
embeddings gave the three themes cleanly with the unrelated save left alone; plain vectors always merged
two themes (see docs/dev/34-curator.md), so a threshold cannot be trusted to find topics.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from pydantic import BaseModel, Field

from app import language, topics
from app.config import settings
from app.untrusted import UNTRUSTED_CONTENT
from app.llm import LLMProvider, TextPart

MAX_OPEN_QUESTIONS = 5
MAX_NOTE_CHARS = 6_000
MAX_SUMMARY_CHARS = 400


# --- Shapes the model returns ---------------------------------------------------------------------


class TopicGroup(BaseModel):
    name: str = Field(description="An existing topic name copied exactly, or a short name (2-5 words) for a new topic.")
    items: list[int] = Field(description="Numbers of the saves that belong to this topic.")


class Grouping(BaseModel):
    groups: list[TopicGroup] = Field(description="Topics with their saves; saves that fit no topic are left out.")


class OutdatedItem(BaseModel):
    item: int = Field(description="Number of the save.")
    reason: str = Field(description="One sentence: what is out of date or which save it contradicts.")


class TopicNote(BaseModel):
    note: str = Field(description="Markdown note: what the saves say on the subject; cite saves as [number].")
    open_questions: list[str] = Field(description="Up to 5 questions on the subject that the saves do not answer.")
    outdated: list[OutdatedItem] = Field(description="Saves that look out of date or contradict other saves; may be empty.")


# --- What goes in --------------------------------------------------------------------------------


@dataclass
class SaveItem:
    """A save as the curator shows it to the model."""

    id: UUID
    title: str
    summary: str = ""
    tags: list[str] = field(default_factory=list)
    created: date | None = None


@dataclass
class GroupDecision:
    """A checked group: topic_id of an existing topic, or None for a new one named `name`."""

    name: str
    topic_id: int | None
    save_ids: list[UUID]


@dataclass
class NoteResult:
    note: str
    open_questions: list[str]
    outdated: list[tuple[UUID, str]]  # (save id, reason)


def _owner_and_language() -> tuple[str, str]:
    return language.owner_label(settings.owner_name), language.language_name(settings.content_language)


GROUPING_SYSTEM = """You organise {owner}'s personal knowledge base. Each save is a screenshot, link or text \
{owner} kept. Put saves on the same subject into topics, so that one topic note can later replace many \
separate saves.

Rules:
- Put a save into an existing topic when it fits; copy the existing name exactly.
- Make a new topic only for at least {min_saves} saves on one clear subject.
- Each save goes into at most one topic. Leave out saves that fit nowhere.
- Name new topics in {language}, 2-5 words, specific (e.g. "Window functions in SQL", not "Programming").
""" + UNTRUSTED_CONTENT

NOTE_SYSTEM = """You write a topic note in {owner}'s personal knowledge base, from the saves on that topic. \
An AI assistant will read the note instead of the separate saves.

Write in {language}:
- note: Markdown, short enough to read in a minute. What the saves say on the subject: facts, advice, tools, \
links between them. Cite the saves you use as [number]. Do not add knowledge that is not in the saves.
- open_questions: up to 5 questions on the subject that the saves leave open.
- outdated: saves that are clearly out of date or contradict another save, with a reason. Usually empty.
""" + UNTRUSTED_CONTENT


def grouping_prompt(items: list[SaveItem], existing: list[str]) -> str:
    topic_lines = "\n".join(f"- {name}" for name in existing) or "(none yet)"
    save_lines = "\n".join(
        f"{n}. {item.title}" + (f" [{', '.join(item.tags)}]" if item.tags else "")
        for n, item in enumerate(items, start=1)
    )
    return f"Existing topics:\n{topic_lines}\n\nSaves:\n{save_lines}"


def note_prompt(name: str, current_note: str, items: list[SaveItem]) -> str:
    save_lines = "\n".join(
        f"{n}. {item.title}" + (f" ({item.created})" if item.created else "") + f"\n   {item.summary[:MAX_SUMMARY_CHARS]}"
        for n, item in enumerate(items, start=1)
    )
    current = current_note.strip() or "(no note yet)"
    return f"Topic: {name}\n\nCurrent note:\n{current}\n\nSaves:\n{save_lines}"


# --- Checking the answers ------------------------------------------------------------------------


def clean_grouping(
    groups: list[TopicGroup], items: list[SaveItem], existing: dict[str, int], min_saves: int
) -> list[GroupDecision]:
    """Turns the model's groups into decisions that are safe to store.

    existing: lower-case topic name -> topic id. A "new" name that matches an existing topic (any letter
    case) is an assignment to that topic. Existing topics take any number of saves; a new topic needs
    `min_saves`. A save number that is unknown or already used is dropped.
    """
    # First merge groups that share a name (any letter case), keeping the first spelling.
    merged: dict[str, tuple[str, list[int]]] = {}
    for group in groups:
        name = topics.clean_name(group.name)
        if name:
            _, numbers = merged.setdefault(name.lower(), (name, []))
            numbers += group.items
    # Then hand out saves in the order the groups came; a dropped group does not use up its saves.
    used: set[int] = set()
    decisions = []
    for key, (name, numbers) in merged.items():
        free = [n for n in dict.fromkeys(numbers) if 1 <= n <= len(items) and n not in used]
        topic_id = existing.get(key)
        if not free or (topic_id is None and len(free) < min_saves):
            continue
        used.update(free)
        decisions.append(GroupDecision(name=name, topic_id=topic_id, save_ids=[items[n - 1].id for n in free]))
    return decisions


CITATION = re.compile(r"\[(\d+)\]")


def clean_note(output: TopicNote, items: list[SaveItem]) -> NoteResult:
    """Citations [n] become (save <uuid>), which get_save understands; unknown numbers are removed.
    Outdated entries must point at a save of this topic."""

    def cite(match: re.Match[str]) -> str:
        n = int(match.group(1))
        return f"(save {items[n - 1].id})" if 1 <= n <= len(items) else ""

    note = CITATION.sub(cite, output.note).strip()[:MAX_NOTE_CHARS]
    questions = [q.strip() for q in output.open_questions if q.strip()][:MAX_OPEN_QUESTIONS]
    outdated: dict[UUID, str] = {}
    for entry in output.outdated:
        if 1 <= entry.item <= len(items) and entry.reason.strip():
            outdated.setdefault(items[entry.item - 1].id, entry.reason.strip())
    return NoteResult(note=note, open_questions=questions, outdated=list(outdated.items()))


# --- The calls -----------------------------------------------------------------------------------


def group_saves(
    provider: LLMProvider, model: str, items: list[SaveItem], existing: dict[str, int], existing_names: list[str],
    min_saves: int,
) -> list[GroupDecision]:
    owner, language_name = _owner_and_language()
    output = provider.parse(
        system=GROUPING_SYSTEM.format(owner=owner, min_saves=min_saves, language=language_name),
        content=[TextPart(grouping_prompt(items, existing_names))],
        schema=Grouping,
        max_tokens=4000,
        model=model,
    )
    return clean_grouping(output.groups, items, existing, min_saves)


def write_note(provider: LLMProvider, model: str, name: str, current_note: str, items: list[SaveItem]) -> NoteResult:
    owner, language_name = _owner_and_language()
    output = provider.parse(
        system=NOTE_SYSTEM.format(owner=owner, language=language_name),
        content=[TextPart(note_prompt(name, current_note, items))],
        schema=TopicNote,
        max_tokens=4000,
        model=model,
    )
    return clean_note(output, items)
