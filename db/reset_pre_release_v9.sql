\set ON_ERROR_STOP on
\echo 'SpryteAI clean-v9 is intended for the pre-release/dev database only.'
DROP SCHEMA IF EXISTS public CASCADE;
CREATE SCHEMA public;
\ir schema_v9_clean.sql
\echo 'SpryteAI clean-v9 schema reset complete.'
