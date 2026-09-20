\set ON_ERROR_STOP on
\echo 'WARNING: This destroys the entire public schema in the current database.'
\echo 'SpryteAI clean-v8 is intended for the pre-release/dev database only.'

BEGIN;
DROP SCHEMA IF EXISTS public CASCADE;
CREATE SCHEMA public;
\ir schema_v8_clean.sql
COMMIT;

\echo 'SpryteAI clean-v8 schema reset complete.'
