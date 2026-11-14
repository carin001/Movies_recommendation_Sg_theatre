-- Flyway migration (OceanBase / MySQL dialect). All DDL lives here, never in code.
--
-- The catalogue is a cache of the now-showing slate: one row per film plus its
-- genres and people. Ratings hang off the movie id but carry no foreign key — a
-- film that leaves cinemas stays rateable in the taste profile, and cascading
-- deletes are done in application code (OceanBase dislikes self-referencing
-- ON DELETE CASCADE, and we avoid the whole class of problem).

CREATE TABLE movies (
    id            BIGINT        NOT NULL,
    title         VARCHAR(255)  NOT NULL,
    overview      TEXT          NULL,
    poster_path   VARCHAR(255)  NULL,
    backdrop_path VARCHAR(255)  NULL,
    release_date  DATE          NULL,
    runtime       INT           NULL,
    vote_average  DECIMAL(3,1)  NULL,
    popularity    DECIMAL(12,3) NULL,
    source        VARCHAR(16)   NOT NULL DEFAULT 'tmdb',
    now_showing   TINYINT       NOT NULL DEFAULT 1,
    cached_at     DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_movies_popularity (popularity),
    KEY idx_movies_now_showing (now_showing)
) DEFAULT CHARSET = utf8mb4;

-- now_showing = 1 means in the current slate. Films that leave cinemas are kept
-- with a 0 rather than deleted, so the ratings pointing at them keep informing a
-- user's taste profile. They just stop being recommended or browsable.

CREATE TABLE movie_genres (
    movie_id BIGINT      NOT NULL,
    genre    VARCHAR(64) NOT NULL,
    PRIMARY KEY (movie_id, genre),
    KEY idx_movie_genres_genre (genre)
) DEFAULT CHARSET = utf8mb4;

CREATE TABLE movie_people (
    movie_id    BIGINT       NOT NULL,
    role        VARCHAR(16)  NOT NULL,
    position    INT          NOT NULL DEFAULT 0,
    person_name VARCHAR(255) NOT NULL,
    PRIMARY KEY (movie_id, role, position),
    KEY idx_movie_people_name (person_name)
) DEFAULT CHARSET = utf8mb4;

CREATE TABLE ratings (
    user_key   VARCHAR(320) NOT NULL,
    movie_id   BIGINT       NOT NULL,
    score      TINYINT      NOT NULL,
    created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (user_key, movie_id),
    KEY idx_ratings_movie (movie_id)
) DEFAULT CHARSET = utf8mb4;

-- Small key/value sidebar for sync bookkeeping (when the slate was last pulled).
CREATE TABLE app_metadata (
    meta_key   VARCHAR(64)  NOT NULL,
    meta_value VARCHAR(255) NULL,
    updated_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (meta_key)
) DEFAULT CHARSET = utf8mb4;