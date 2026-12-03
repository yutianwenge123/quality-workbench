DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'qa_reader') THEN
        CREATE ROLE qa_reader LOGIN PASSWORD 'learning_read_only';
    END IF;
END
$$;
GRANT CONNECT ON DATABASE quality_agent TO qa_reader;
GRANT USAGE ON SCHEMA public TO qa_reader;
GRANT SELECT ON TABLE public.inspection_events TO qa_reader;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
