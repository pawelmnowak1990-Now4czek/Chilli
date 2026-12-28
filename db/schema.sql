-- Chilli database schema. Runs automatically on the first start of the Postgres container.

CREATE EXTENSION IF NOT EXISTS vector;
-- gen_random_uuid() is built in since Postgres 13, the pgcrypto extension is not needed.

CREATE TABLE IF NOT EXISTS saves (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at    timestamptz NOT NULL DEFAULT now(),

    -- where the save came from
    source_type   text NOT NULL CHECK (source_type IN ('screenshot', 'link', 'text')),
    image_path    text,          -- downsized copy of the screenshot on the server disk
    url           text,          -- from the share sheet or read from the screenshot
    source_app    text,          -- e.g. LinkedIn, X; recognised by the model

    -- what the model read from it (empty until processed)
    title         text,
    summary       text,
    content_text  text,
    kind          text CHECK (kind IN ('pomysł', 'artykuł', 'narzędzie', 'produkt', 'inne')),
    tags          text[] NOT NULL DEFAULT '{}',

    -- vector for search by meaning; 384 dimensions = a small multilingual model.
    -- Switching the embedding model to a different size requires changing this column.
    embedding     vector(384),

    -- lifecycle of the save
    status        text NOT NULL DEFAULT 'nowy'
                  CHECK (status IN ('nowy', 'przejrzany', 'wykorzystany', 'archiwum')),
    note          text,

    -- state of background processing
    processed_at  timestamptz,
    error         text
);

-- browsing from the newest
CREATE INDEX IF NOT EXISTS saves_created_at_idx ON saves (created_at DESC);

-- filtering by status (weekly summaries)
CREATE INDEX IF NOT EXISTS saves_status_idx ON saves (status);

-- full-text search; the 'simple' configuration, because Postgres has no built-in Polish one
CREATE INDEX IF NOT EXISTS saves_fts_idx ON saves USING gin (
    to_tsvector('simple',
        coalesce(title, '') || ' ' || coalesce(summary, '') || ' ' || coalesce(content_text, ''))
);

-- search by tags
CREATE INDEX IF NOT EXISTS saves_tags_idx ON saves USING gin (tags);

-- There is deliberately no vector index: with a few thousand rows a full scan
-- is fast and exact. Add HNSW only when queries start to slow down.

-- ---------------------------------------------------------------------------
-- Changes added after the MVP. They must be safe to run many times (IF NOT EXISTS):
-- the service runs this whole file on every start (app/db.py apply_schema),
-- so a running database on the server gets the new columns without manual SQL.
-- ---------------------------------------------------------------------------

-- Stage 1: merging duplicates. A screenshot of the same post that also arrived as a link
-- points to that link and disappears from search and lists. Nothing is deleted: clearing
-- the column (UPDATE saves SET duplicate_of = NULL ...) brings the screenshot back. So does deleting the link.
ALTER TABLE saves ADD COLUMN IF NOT EXISTS duplicate_of uuid REFERENCES saves (id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS saves_duplicate_of_idx ON saves (duplicate_of);

-- Stage 3: rating how useful saves are for the owner's projects.
-- The owner keeps the project list themselves (MCP tool upsert_project), it does not go into the repo.
-- There is deliberately no user column: accounts are outside the MVP scope. With many users
-- projects will get an owner, and save_projects will inherit it through the save.
CREATE TABLE IF NOT EXISTS projects (
    id          serial PRIMARY KEY,
    name        text NOT NULL UNIQUE,
    description text NOT NULL DEFAULT '',
    active      boolean NOT NULL DEFAULT true,   -- inactive ones do not take part in new ratings
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- One rating per (save, project) pair. No row = the model decided the save does not fit the project.
-- ON DELETE CASCADE: deleting a save or a project deletes its ratings too.
CREATE TABLE IF NOT EXISTS save_projects (
    save_id    uuid NOT NULL REFERENCES saves (id) ON DELETE CASCADE,
    project_id integer NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    score      smallint NOT NULL CHECK (score BETWEEN 1 AND 10),
    reason     text NOT NULL DEFAULT '',
    PRIMARY KEY (save_id, project_id)
);
CREATE INDEX IF NOT EXISTS save_projects_project_idx ON save_projects (project_id, score DESC);

-- When the save was last rated. Tells "rated, nothing fits" apart from "not rated yet".
ALTER TABLE saves ADD COLUMN IF NOT EXISTS rated_at timestamptz;

-- Stage 4: resurfacing saves (the "From the archive" section and reminders, app/recall.py).
-- The reminder day, counted by the date in TIMEZONE (the owner's time zone) and not by the hour: a reminder set
-- in the evening "in 7 days" should land in the morning review of the seventh day, not the eighth.
-- It is cleared by a status change (set_status) or by remind_save with days = 0.
ALTER TABLE saves ADD COLUMN IF NOT EXISTS remind_at date;
CREATE INDEX IF NOT EXISTS saves_remind_at_idx ON saves (remind_at) WHERE remind_at IS NOT NULL;

-- Stage 4: a copy of the page content from the save's address. Links break and posts disappear, so
-- whatever the server fetched from the page always stays in the database, also when content_text got
-- the text from the screenshot (the page gave only a scrap). NULL = the page was not fetched or the fetch failed.
ALTER TABLE saves ADD COLUMN IF NOT EXISTS page_text text;

-- Stage 4: RSS/Atom feed subscriptions (app/feeds.py). Entries do NOT go to saves: that table holds only
-- things the owner picked themselves. The model rates a feed entry against the projects, and only highly
-- rated ones reach the morning review; only "save" turns one into an ordinary save (save_id).
CREATE TABLE IF NOT EXISTS feeds (
    id          serial PRIMARY KEY,
    url         text NOT NULL UNIQUE,
    title       text,
    active      boolean NOT NULL DEFAULT true,   -- false = subscription paused, entries stay
    created_at  timestamptz NOT NULL DEFAULT now(),
    checked_at  timestamptz,                     -- last fetch of the feed (successful or not)
    error       text                             -- error of the last fetch; NULL = works
);

CREATE TABLE IF NOT EXISTS feed_entries (
    id           serial PRIMARY KEY,
    feed_id      integer NOT NULL REFERENCES feeds (id) ON DELETE CASCADE,
    entry_key    text NOT NULL,                  -- entry guid, or when missing: the address or the title
    url          text,
    title        text,
    summary      text,                           -- description from the feed, without HTML
    published_at timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now(),  -- when Chilli saw the entry
    rated_at     timestamptz,                    -- NULL = waiting to be rated
    best_score   smallint,                       -- highest rating 1-10; NULL = nothing fits or skipped
    ratings      jsonb NOT NULL DEFAULT '[]',    -- [{project, score, reason}]
    save_id      uuid REFERENCES saves (id) ON DELETE SET NULL,  -- entry saved as an ordinary save
    UNIQUE (feed_id, entry_key)
);
CREATE INDEX IF NOT EXISTS feed_entries_score_idx ON feed_entries (created_at DESC, best_score);

-- X (Twitter) bookmarks import (app/x_bookmarks.py), opt-in through X_CLIENT_ID / X_CLIENT_SECRET.
-- One connected X account per instance (id is always 1). The tokens give read access to the
-- owner's X account: they stay in this table only and are never logged. Database backups contain them.
CREATE TABLE IF NOT EXISTS x_account (
    id               smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    user_id          text NOT NULL,
    username         text,
    access_token     text NOT NULL,
    refresh_token    text,
    expires_at       timestamptz NOT NULL,           -- when the access token stops working
    first_sync_done  boolean NOT NULL DEFAULT false, -- false = the next sync is the first one
    connected_at     timestamptz NOT NULL DEFAULT now(),
    synced_at        timestamptz,                    -- last sync attempt (successful or not)
    error            text                            -- error of the last sync; NULL = works
);

-- OAuth "state" values handed out by /x/connect, each usable once within a few minutes.
-- The PKCE code_verifier waits here for the callback.
CREATE TABLE IF NOT EXISTS x_oauth_state (
    state          text PRIMARY KEY,
    code_verifier  text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- Bookmark (post) ids already handled, imported or not, so they never come back as new.
CREATE TABLE IF NOT EXISTS x_bookmark_seen (
    tweet_id  text PRIMARY KEY,
    save_id   uuid REFERENCES saves (id) ON DELETE SET NULL,  -- NULL = only marked as seen
    seen_at   timestamptz NOT NULL DEFAULT now()
);

-- Knowledge gaps (app/gaps.py): what an AI assistant looked for in Chilli and did not find, or found
-- wrong or out of date. Reported over MCP (report_gap); a new save close in meaning makes a gap a
-- 'candidate', and the owner confirms it (resolve_gap). Nothing here costs a model call.
CREATE TABLE IF NOT EXISTS knowledge_gaps (
    id              serial PRIMARY KEY,
    created_at      timestamptz NOT NULL DEFAULT now(),
    question        text NOT NULL,                    -- what the assistant was looking for, one sentence
    kind            text NOT NULL DEFAULT 'missing'
                    CHECK (kind IN ('missing', 'wrong', 'stale')),
    context         text NOT NULL DEFAULT '',         -- what task the assistant was doing
    suggestion      text NOT NULL DEFAULT '',         -- optional: the correct fact or a source worth saving
    save_id         uuid REFERENCES saves (id) ON DELETE SET NULL,          -- the wrong or stale save
    project_id      integer REFERENCES projects (id) ON DELETE SET NULL,
    embedding       vector(384),                      -- of the question: repeats and matching new saves
    times_reported  integer NOT NULL DEFAULT 1,
    status          text NOT NULL DEFAULT 'open'
                    CHECK (status IN ('open', 'candidate', 'closed', 'dismissed')),
    closed_by       uuid REFERENCES saves (id) ON DELETE SET NULL,          -- the save that may answer it
    closed_at       timestamptz
);
CREATE INDEX IF NOT EXISTS knowledge_gaps_status_idx ON knowledge_gaps (status, created_at DESC);

-- Own sites: pages the owner publishes themselves (a product's website, changelog, blog, own repository).
-- A save or an RSS entry from such a page is the owner's own content, not a find: it stays searchable,
-- but it is marked (own_project) and left out of top_saves, from_archive and feed_highlights.
-- Each entry is a domain ('example.com', subdomains included) or a domain with a path prefix
-- ('github.com/owner'), stored normalised by app/own_sites.py: lowercase, no scheme, no 'www.'.
ALTER TABLE projects ADD COLUMN IF NOT EXISTS own_sites text[] NOT NULL DEFAULT '{}';

-- 'https://www.Example.com:8080/Blog/post?x=1#top' -> 'example.com/blog/post'; NULL when it is not a URL.
-- CREATE OR REPLACE keeps it safe to run on every start, like the rest of this file.
CREATE OR REPLACE FUNCTION url_site(url text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT regexp_replace(
               lower(substring(url FROM '^[a-zA-Z][a-zA-Z0-9+.-]*://(?:[^/?#@]*@)?([^/?#:]+)')),
               '^www\.', '')
           || lower(coalesce(substring(url FROM '^[a-zA-Z][a-zA-Z0-9+.-]*://[^/?#]*(/[^?#]*)'), ''))
$$;

-- The name of the project whose own sites contain the URL, or NULL when the URL is nobody's own.
-- An entry matches its domain and every subdomain ('example.com' covers 'blog.example.com'),
-- and when it has a path, that path and everything below it ('github.com/owner' covers
-- 'github.com/owner/repo' but not 'github.com/owner2'). Inactive projects count too: a finished
-- project's website is still the owner's own.
CREATE OR REPLACE FUNCTION own_project(url text) RETURNS text
LANGUAGE sql STABLE AS $$
    WITH site AS (
        SELECT split_part(url_site(url), '/', 1) AS host,
               substring(url_site(url) FROM '/.*$') AS path
    )
    SELECT p.name
    FROM projects p
    CROSS JOIN LATERAL unnest(p.own_sites) AS own(entry)
    CROSS JOIN site
    WHERE (site.host = split_part(own.entry, '/', 1)
           OR right(site.host, length(split_part(own.entry, '/', 1)) + 1) = '.' || split_part(own.entry, '/', 1))
      AND (position('/' IN own.entry) = 0
           OR coalesce(site.path, '') = substring(own.entry FROM '/.*$')
           OR left(coalesce(site.path, ''), length(substring(own.entry FROM '/.*$')) + 1)
              = substring(own.entry FROM '/.*$') || '/')
    ORDER BY p.name
    LIMIT 1
$$;

-- Stage 7c: searches that found nothing close (app/search_misses.py). Only written when
-- LOG_SEARCH_MISSES=true, because it stores the text of the owner's questions.
-- A miss repeated often enough becomes a knowledge gap on the next curator run (gap_id, handled_at).
CREATE TABLE IF NOT EXISTS search_misses (
    id             serial PRIMARY KEY,
    created_at     timestamptz NOT NULL DEFAULT now(),
    query          text NOT NULL,
    best_distance  real,                   -- cosine distance of the closest save; NULL when no save has a vector
    embedding      vector(384),            -- of the query ("query:" vector), to group repeats
    handled_at     timestamptz,            -- when the curator looked at it
    gap_id         integer REFERENCES knowledge_gaps (id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS search_misses_open_idx ON search_misses (created_at) WHERE handled_at IS NULL;

-- Stage 7c: topic notes written by the curator (app/curator.py, app/topics.py): many saves on one
-- subject turned into one note that an assistant reads instead of ten separate results.
-- The name is the handle for get_topic, unique regardless of letter case.
CREATE TABLE IF NOT EXISTS topics (
    id              serial PRIMARY KEY,
    name            text NOT NULL,
    note            text NOT NULL DEFAULT '',        -- Markdown: what Chilli knows on the subject
    open_questions  text[] NOT NULL DEFAULT '{}',    -- what the saves do not answer
    locked          boolean NOT NULL DEFAULT false,  -- owner edited the note: the curator only appends
    created_at      timestamptz NOT NULL DEFAULT now(),
    curated_at      timestamptz                      -- last note written; NULL = waiting for its first note
);
CREATE UNIQUE INDEX IF NOT EXISTS topics_name_idx ON topics (lower(name));

-- Which saves a topic covers. A save belongs to at most one topic (unique save_id), so every
-- search result can name its topic.
CREATE TABLE IF NOT EXISTS topic_saves (
    topic_id  integer NOT NULL REFERENCES topics (id) ON DELETE CASCADE,
    save_id   uuid NOT NULL REFERENCES saves (id) ON DELETE CASCADE,
    added_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (topic_id, save_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS topic_saves_save_idx ON topic_saves (save_id);

-- One row per curator run: what it did and how many model calls it cost.
CREATE TABLE IF NOT EXISTS curator_runs (
    id              serial PRIMARY KEY,
    started_at      timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    saves_assigned  integer NOT NULL DEFAULT 0,
    topics_written  integer NOT NULL DEFAULT 0,
    gaps_reported   integer NOT NULL DEFAULT 0,   -- new gaps: outdated saves and repeated search misses
    gaps_matched    integer NOT NULL DEFAULT 0,   -- open gaps that a topic's save may answer ('candidate')
    llm_calls       integer NOT NULL DEFAULT 0,   -- every model call, failed ones included
    error           text
);

-- Who reported a gap: '' for an assistant over MCP, 'curator' for an outdated save the curator
-- found, 'search' for a repeated search miss.
ALTER TABLE knowledge_gaps ADD COLUMN IF NOT EXISTS client text NOT NULL DEFAULT '';

-- Saves the curator offered to the model for grouping and that were left without a topic. The next run
-- offers never-offered saves first, then the ones offered longest ago, so saves that fit no topic
-- cannot keep the rest out of the size-limited prompt forever.
CREATE TABLE IF NOT EXISTS curator_offers (
    save_id     uuid PRIMARY KEY REFERENCES saves (id) ON DELETE CASCADE,
    offered_at  timestamptz NOT NULL DEFAULT now()
);

-- The nightly curator (CURATOR_ENABLED, app/curator_schedule.py) remembers here which night it has
-- already handled, including nights it skipped because there was nothing new. Without it a restart
-- during the day would take an idle night for a missed one and run in the middle of the day.
-- One row at most (id is always 1).
CREATE TABLE IF NOT EXISTS curator_schedule (
    id            integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    checked_slot  timestamptz NOT NULL   -- the scheduled moment (CURATOR_TIME on some day) last handled
);

-- 0.3.0: the same link saved again does not make a second save (app/link_key.py, app/saves.py insert_link).
-- url_key is the normalised address ('https://www.example.com/post/?utm_source=x' -> 'example.com/post',
-- an X post -> 'x.com/status/<number>'), filled for links when they are saved.
-- Deliberately NOT a unique index: rows saved before 0.3.0 may already hold duplicates, and this file
-- runs on every start, so a unique index would stop the service until they are merged. Two saves of
-- the same link at the same moment are kept apart by an advisory lock on the key instead. Existing
-- rows get their key, and existing duplicates are merged (hidden with duplicate_of, nothing deleted),
-- only by the one-time command `python -m app.merge_duplicates --apply` (docs/dev/40-dedupe-x-posts.md).
ALTER TABLE saves ADD COLUMN IF NOT EXISTS url_key text;
CREATE INDEX IF NOT EXISTS saves_url_key_idx ON saves (url_key) WHERE url_key IS NOT NULL;

-- Model calls per day and per source (app/llm_usage.py). The model runs on the owner's key and much
-- of the work is in the background (RSS ratings, curator), so this shows what costs what.
-- day is the owner's day (TIMEZONE), source e.g. 'save', 'rating', 'rss', 'curator', 'doctor'.
-- calls counts every call, failed ones included; failed counts the ones that raised an error.
-- One row per (day, source), raised with INSERT ... ON CONFLICT DO UPDATE. Read with:
--   SELECT source, sum(calls), sum(failed) FROM llm_calls WHERE day > current_date - 7 GROUP BY source;
CREATE TABLE IF NOT EXISTS llm_calls (
    day     date    NOT NULL,
    source  text    NOT NULL,
    calls   integer NOT NULL DEFAULT 0,
    failed  integer NOT NULL DEFAULT 0,
    PRIMARY KEY (day, source)
);

-- Is recall used? Calls of the MCP tools per day, tool and client program (app/tool_usage.py).
-- Only names and numbers: no questions, arguments or answers. day is the owner's day (TIMEZONE),
-- client is the program name from the User-Agent header ('' when there is none), failed counts the
-- refused calls and is included in calls. Read with:
--   SELECT tool, sum(calls) FROM tool_calls WHERE day > current_date - 14 GROUP BY tool ORDER BY 2 DESC;
CREATE TABLE IF NOT EXISTS tool_calls (
    day     date    NOT NULL,
    tool    text    NOT NULL,
    client  text    NOT NULL DEFAULT '',
    calls   integer NOT NULL DEFAULT 0,
    failed  integer NOT NULL DEFAULT 0,
    PRIMARY KEY (day, tool, client)
);

-- Every change of a save's status (app/search.py set_status). saves.status holds only the current
-- value; this shows when the owner decided. A log and not a "changed at" column, because the question
-- "was a save decided on within 14 days" needs the first decision, which a second one would overwrite.
CREATE TABLE IF NOT EXISTS status_log (
    id          bigserial   PRIMARY KEY,
    save_id     uuid        NOT NULL REFERENCES saves (id) ON DELETE CASCADE,
    changed_at  timestamptz NOT NULL DEFAULT now(),
    old_status  text        NOT NULL,
    new_status  text        NOT NULL
);
CREATE INDEX IF NOT EXISTS status_log_save_idx ON status_log (save_id, changed_at);

-- The full-text document of a save, stored instead of computed in every search (app/search.py).
-- GENERATED ... STORED: Postgres fills it for existing rows here and after every change of the three texts,
-- so no code writes to it. Adding it rewrites the table once (under a second for hundreds of saves).
-- saves_fts_idx (the same expression as an index) stays, so an older version of the service still works
-- on this database after a rollback.
ALTER TABLE saves ADD COLUMN IF NOT EXISTS search_text tsvector GENERATED ALWAYS AS (
    to_tsvector('simple',
        coalesce(title, '') || ' ' || coalesce(summary, '') || ' ' || coalesce(content_text, ''))
) STORED;
CREATE INDEX IF NOT EXISTS saves_search_text_idx ON saves USING gin (search_text);
