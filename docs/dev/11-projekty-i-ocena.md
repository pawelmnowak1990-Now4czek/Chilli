# The owner's projects and rating how useful saves are

The request (23.11.2026): for every save Chilli should suggest which of the owner's projects it may be useful for, and rate
the usefulness on a scale of 1-10. Later one can ask for a list of the most useful saves.

What was built:

- `db/schema.sql` (additions only):
  - `projects`: name (unique), description, `active`. The list lives in the database, not in the repository.
  - `save_projects`: one rating 1-10 and a short reason per (save, project) pair.
    No row means the save does not fit the project. Deleting a save or a project deletes the ratings.
  - `saves.rated_at`: when the save was rated. NULL = not rated yet (different from "rated, nothing fits", which gives
    rated_at and zero rows in save_projects).
- `app/relevance.py`: a separate, cheap Claude call after a save is processed. It gets the title, summary, tags, the
  beginning of the content and the active projects. The answer is cleaned up in Python: unknown projects are dropped, the
  score is clamped to 1-10. Without active projects the API is not called.
- `app/processing.py`: the rating at the end of processing. Its failure does not mark the save as failed, the save is only
  left without a rating (`rated_at` NULL).
- `app/projects.py`: the SQL for projects and ratings, including the list of the best.
- MCP, new tools:
  - `list_projects`: projects with the number of matching saves,
  - `upsert_project(name, description, active)`: adding or changing; `active=false` finishes a project: new saves are not
    rated for it, and `top_saves` without a project skips it. Its old ratings stay visible through
    `top_saves(project=...)` until `rerate --all` replaces them,
  - `top_saves(project, days, min_score, limit)`: highest rating first. Without a project the save's best rating among
    active projects counts. The archive and hidden duplicates are skipped.
  - `get_save` also returns `projects` (project, score, reason).
- `app/rerate.py`: rating old saves; it does not touch the title, the content or the embedding.

The rating depends on the project descriptions, so a description should say what the project needs
(e.g. "vegetables on a small balcony, looking for watering ideas and compact varieties"), not only what it is.

On the server, after the deployment (the schema arrives by itself when the service starts):

1. Enter the list of projects, e.g. in a conversation with Claude: "add project X to Chilli: description".
2. Rate the old saves:

```
cd /opt/chilli
docker compose exec api python -m app.rerate            # preview: how many saves, writes nothing
docker compose exec api python -m app.rerate --apply    # rate the unrated ones
docker compose exec api python -m app.rerate --all --apply   # rate all of them again
```

Every rating is one paid Claude call per save (short text, no image).

Not done: a new project does not start a new rating of old saves by itself, `rerate --all` has to be run.
