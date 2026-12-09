-- aggregate counters: one row per (day, city, country)
CREATE TABLE IF NOT EXISTS visits (
  day     TEXT    NOT NULL,
  city    TEXT    NOT NULL,
  country TEXT    NOT NULL,
  lat     REAL,
  lon     REAL,
  count   INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, city, country)
);

CREATE INDEX IF NOT EXISTS idx_visits_day ON visits(day);
