"""SQLite memory: which jobs were seen/posted, posted job details, and the health of each source."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from .models import Job


class Store:
    def __init__(self, path: Path | str):
        # path may be ":memory:" for a throwaway database (used by --dry-run).
        self.db = sqlite3.connect(path)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS seen (
                key        TEXT PRIMARY KEY,
                fuzzy_key  TEXT,
                url_key    TEXT,
                posted     INTEGER NOT NULL DEFAULT 0,
                first_seen REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS seen_fuzzy ON seen (fuzzy_key) WHERE posted = 1;
            CREATE INDEX IF NOT EXISTS seen_url ON seen (url_key) WHERE posted = 1;
            CREATE TABLE IF NOT EXISTS sources (
                source_key   TEXT PRIMARY KEY,
                seeded       INTEGER NOT NULL DEFAULT 0,
                last_ok      REAL,
                last_error   TEXT,
                failures     INTEGER NOT NULL DEFAULT 0,
                alerted      INTEGER NOT NULL DEFAULT 0,
                last_count   INTEGER
            );
            -- Details of matching jobs (posted in a channel or not), for the /jobbot command.
            CREATE TABLE IF NOT EXISTS posts (
                key         TEXT PRIMARY KEY,
                company     TEXT NOT NULL,
                title       TEXT NOT NULL,
                url         TEXT NOT NULL,
                locations   TEXT NOT NULL,
                country     TEXT,
                category    TEXT,
                sponsorship TEXT,
                job_date    REAL NOT NULL   -- the posting date, or when we posted it if unknown
            );
            CREATE INDEX IF NOT EXISTS posts_date ON posts (job_date);
            CREATE TABLE IF NOT EXISTS stats (
                day    TEXT PRIMARY KEY,
                posted INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        # Columns added after the first release. CREATE TABLE IF NOT EXISTS leaves an existing
        # database alone, so add any that are missing.
        self._add_columns("seen", {"campus_key": "TEXT", "campus": "INTEGER NOT NULL DEFAULT 0"})
        # When a source was last turned away by a rate limit or maintenance page (NULL once it
        # works again). Those sources aren't broken, so they're reported apart from failures.
        self._add_columns("sources", {"limited_at": "REAL"})
        self._add_columns("posts", {"posted": "INTEGER NOT NULL DEFAULT 1",
                                    "url_key": "TEXT", "fuzzy_key": "TEXT"})
        self.db.executescript(
            """
            CREATE INDEX IF NOT EXISTS seen_campus ON seen (campus_key) WHERE posted = 1;
            CREATE INDEX IF NOT EXISTS posts_url ON posts (url_key);
            CREATE INDEX IF NOT EXISTS posts_fuzzy ON posts (fuzzy_key);
            """
        )
        self.db.commit()

    def _add_columns(self, table: str, columns: dict[str, str]):
        have = {row[1] for row in self.db.execute(f"PRAGMA table_info({table})")}
        for name, kind in columns.items():
            if name not in have:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    # ---------------------------------------------------------------- jobs

    def unseen(self, keys: list[str]) -> set[str]:
        if not keys:
            return set()
        found = set()
        for i in range(0, len(keys), 500):
            chunk = keys[i:i + 500]
            q = f"SELECT key FROM seen WHERE key IN ({','.join('?' * len(chunk))})"
            found.update(r[0] for r in self.db.execute(q, chunk))
        return set(keys) - found

    def already_posted(self, job: Job) -> bool:
        """True if the same job was already posted from another source or for another campus.

        Matches on company + title + first location, on the same apply link, or on the same
        company and title apart from a school suffix (see Job.campus_key).
        """
        campus_key, is_campus = job.campus_key
        return self.db.execute(
            "SELECT 1 FROM seen WHERE posted = 1 AND (fuzzy_key = ? OR url_key = ? "
            "OR (campus_key = ? AND (campus = 1 OR ? = 1))) LIMIT 1",
            (job.fuzzy_key, job.url_key, campus_key, int(is_campus)),
        ).fetchone() is not None

    def mark(self, jobs: list[Job], posted: bool):
        """Remember jobs as seen (and whether they were posted)."""
        now = time.time()
        self.db.executemany(
            "INSERT INTO seen (key, fuzzy_key, url_key, campus_key, campus, posted, first_seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET posted = MAX(posted, excluded.posted)",
            [(j.key, j.fuzzy_key, j.url_key, *j.campus_key, int(posted), now) for j in jobs],
        )
        if posted and jobs:
            day = time.strftime("%Y-%m-%d")
            self.db.execute(
                "INSERT INTO stats (day, posted) VALUES (?, ?) "
                "ON CONFLICT(day) DO UPDATE SET posted = posted + excluded.posted", (day, len(jobs)))
        self.db.commit()

    def save_match(self, job: Job, sponsorship: str | None, posted: bool = True):
        """Keep a matching job's details so /jobbot can list it, whether or not it was
        posted in a channel. The same job from a second source is stored once."""
        if not posted and self.db.execute(
                "SELECT 1 FROM posts WHERE url_key = ? OR fuzzy_key = ? LIMIT 1",
                (job.url_key, job.fuzzy_key)).fetchone():
            return
        job_date = job.posted_at.timestamp() if job.posted_at else time.time()
        self.db.execute(
            "INSERT OR REPLACE INTO posts (key, company, title, url, locations, country, category, "
            "sponsorship, job_date, posted, url_key, fuzzy_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (job.key, job.company, job.title, job.url, " · ".join(job.locations), job.country,
             job.category, sponsorship, job_date, int(posted), job.url_key, job.fuzzy_key))
        # Nobody looks up month-old jobs; keep the table small.
        self.db.execute("DELETE FROM posts WHERE job_date < ?", (time.time() - 60 * 86400,))
        self.db.commit()

    def recent_posts(self, days: int, country: str | None = None,
                     category: str | None = None) -> list[dict]:
        """Matching jobs from the last `days` days (posted in a channel or not), newest first.
        None means any."""
        sql = "SELECT company, title, url, locations, country, category, sponsorship, job_date " \
              "FROM posts WHERE job_date >= ?"
        args: list = [time.time() - days * 86400]
        if country:
            sql += " AND country = ?"
            args.append(country)
        if category:
            sql += " AND category = ?"
            args.append(category)
        cols = ("company", "title", "url", "locations", "country", "category", "sponsorship", "job_date")
        return [dict(zip(cols, row)) for row in self.db.execute(sql + " ORDER BY job_date DESC", args)]

    # ---------------------------------------------------------------- sources

    def is_seeded(self, source_key: str) -> bool:
        row = self.db.execute("SELECT seeded FROM sources WHERE source_key = ?", (source_key,)).fetchone()
        return bool(row and row[0])

    def source_ok(self, source_key: str, count: int):
        self.db.execute(
            "INSERT INTO sources (source_key, seeded, last_ok, failures, alerted, last_count) "
            "VALUES (?, 1, ?, 0, 0, ?) ON CONFLICT(source_key) DO UPDATE SET "
            "seeded = 1, last_ok = excluded.last_ok, failures = 0, alerted = 0, "
            "last_count = excluded.last_count, limited_at = NULL",
            (source_key, time.time(), count))
        self.db.commit()

    def source_limited(self, source_key: str, reason: str):
        """The site asked us to slow down (or is down for maintenance). Clears any failure
        count, since a source that only gets rate limited isn't broken."""
        self.db.execute(
            "INSERT INTO sources (source_key, last_error, limited_at) VALUES (?, ?, ?) "
            "ON CONFLICT(source_key) DO UPDATE SET failures = 0, alerted = 0, "
            "last_error = excluded.last_error, limited_at = excluded.limited_at",
            (source_key, reason[:300], time.time()))
        self.db.commit()

    def source_failed(self, source_key: str, error: str) -> int:
        self.db.execute(
            "INSERT INTO sources (source_key, failures, last_error) VALUES (?, 1, ?) "
            "ON CONFLICT(source_key) DO UPDATE SET failures = failures + 1, last_error = excluded.last_error",
            (source_key, error[:300]))
        self.db.commit()
        return self.db.execute("SELECT failures FROM sources WHERE source_key = ?", (source_key,)).fetchone()[0]

    def mark_alerted(self, source_key: str) -> bool:
        """Return True the first time a failing source is alerted on."""
        cur = self.db.execute(
            "UPDATE sources SET alerted = 1 WHERE source_key = ? AND alerted = 0", (source_key,))
        self.db.commit()
        return cur.rowcount == 1

    def health(self) -> dict:
        total, failing = self.db.execute(
            "SELECT COUNT(*), SUM(failures >= 3) FROM sources").fetchone()
        posted_today = self.db.execute(
            "SELECT posted FROM stats WHERE day = ?", (time.strftime("%Y-%m-%d"),)).fetchone()
        failing_names = [r[0] for r in self.db.execute(
            "SELECT source_key FROM sources WHERE failures >= 3 ORDER BY source_key LIMIT 25")]
        limited = self.db.execute("SELECT COUNT(*) FROM sources WHERE limited_at IS NOT NULL").fetchone()[0]
        return {"sources": total or 0, "failing": failing or 0, "limited": limited,
                "failing_names": failing_names, "posted_today": posted_today[0] if posted_today else 0}
