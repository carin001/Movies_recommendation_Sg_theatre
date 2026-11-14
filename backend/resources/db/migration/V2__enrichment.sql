-- Enrichment: tagline, keywords, SG certification, trailer, full cast, reviews and
-- Rotten Tomatoes scores (via OMDb).
--
-- One logical change per statement, and no foreign keys added here — see the OceanBase
-- notes in V1. Keyword rows are keyed by (movie_id, keyword) so a re-sync is idempotent.

ALTER TABLE movies ADD COLUMN tagline VARCHAR(512) NULL;

ALTER TABLE movies ADD COLUMN certification VARCHAR(16) NULL;

ALTER TABLE movies ADD COLUMN trailer_key VARCHAR(32) NULL;

ALTER TABLE movies ADD COLUMN imdb_id VARCHAR(16) NULL;

ALTER TABLE movies ADD COLUMN rt_critic_score TINYINT NULL;

ALTER TABLE movies ADD COLUMN rt_audience_score TINYINT NULL;

-- Full cast, beyond the five names the recommendation scoring uses.
CREATE TABLE movie_full_cast (
    movie_id    BIGINT       NOT NULL,
    position    INT          NOT NULL DEFAULT 0,
    person_name VARCHAR(255) NOT NULL,
    PRIMARY KEY (movie_id, position),
    KEY idx_full_cast_name (person_name)
) DEFAULT CHARSET = utf8mb4;

CREATE TABLE movie_keywords (
    movie_id BIGINT      NOT NULL,
    keyword  VARCHAR(190) NOT NULL,
    PRIMARY KEY (movie_id, keyword),
    KEY idx_movie_keywords_keyword (keyword)
) DEFAULT CHARSET = utf8mb4;

-- Reviews come from TMDB's API (licensed for this use). Rotten Tomatoes review text is
-- deliberately not stored — see backend/catalog.py.
CREATE TABLE movie_reviews (
    movie_id BIGINT       NOT NULL,
    position INT          NOT NULL DEFAULT 0,
    author   VARCHAR(255) NOT NULL,
    rating   DECIMAL(3,1) NULL,
    excerpt  VARCHAR(512) NOT NULL,
    url      VARCHAR(512) NULL,
    PRIMARY KEY (movie_id, position)
) DEFAULT CHARSET = utf8mb4;