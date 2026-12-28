-- Runs once, when the PostgreSQL volume is first created.
-- Keycloak keeps its own database; the *_test database is for API integration tests.
CREATE DATABASE keycloak;
CREATE DATABASE caresentinel_test;
CREATE EXTENSION IF NOT EXISTS vector;
\connect caresentinel_test
CREATE EXTENSION IF NOT EXISTS vector;
