-- iam_audit schema for keycloak-iam-lab (structure only, no data).
-- Run once on an empty database:
--   psql -U ${PG_USER} -d ${PG_DB} -f sql/kc_audit_schema.sql
-- Generated with pg_dump --schema-only on PostgreSQL 16. The restrict and
-- unrestrict lines that pg_dump adds were removed so the file runs with a plain psql -f.

--
-- PostgreSQL database dump
--


-- Dumped from database version 16.14 (Debian 16.14-1.pgdg13+1)
-- Dumped by pg_dump version 16.14 (Debian 16.14-1.pgdg13+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: iam_audit; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA iam_audit;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: access_events; Type: TABLE; Schema: iam_audit; Owner: -
--

CREATE TABLE iam_audit.access_events (
    id integer NOT NULL,
    event_time timestamp with time zone DEFAULT now() NOT NULL,
    event_type character varying(50) NOT NULL,
    username character varying(255),
    email character varying(255),
    realm character varying(100),
    client_id character varying(255),
    ip_address inet,
    outcome character varying(20),
    error_detail text,
    pci_scope boolean DEFAULT false,
    ingested_at timestamp with time zone DEFAULT now()
);


--
-- Name: access_events_id_seq; Type: SEQUENCE; Schema: iam_audit; Owner: -
--

CREATE SEQUENCE iam_audit.access_events_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: access_events_id_seq; Type: SEQUENCE OWNED BY; Schema: iam_audit; Owner: -
--

ALTER SEQUENCE iam_audit.access_events_id_seq OWNED BY iam_audit.access_events.id;


--
-- Name: provisioning_log; Type: TABLE; Schema: iam_audit; Owner: -
--

CREATE TABLE iam_audit.provisioning_log (
    id integer NOT NULL,
    action_time timestamp with time zone DEFAULT now() NOT NULL,
    action_type character varying(20) NOT NULL,
    performed_by character varying(255) NOT NULL,
    target_username character varying(255) NOT NULL,
    target_role character varying(255),
    justification text,
    compliance_ref character varying(100),
    ticket_id character varying(50)
);


--
-- Name: provisioning_log_id_seq; Type: SEQUENCE; Schema: iam_audit; Owner: -
--

CREATE SEQUENCE iam_audit.provisioning_log_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: provisioning_log_id_seq; Type: SEQUENCE OWNED BY; Schema: iam_audit; Owner: -
--

ALTER SEQUENCE iam_audit.provisioning_log_id_seq OWNED BY iam_audit.provisioning_log.id;


--
-- Name: session_snapshots; Type: TABLE; Schema: iam_audit; Owner: -
--

CREATE TABLE iam_audit.session_snapshots (
    id integer NOT NULL,
    snapshot_time timestamp with time zone DEFAULT now() NOT NULL,
    username character varying(255),
    email character varying(255),
    session_id character varying(255),
    ip_address inet,
    session_start timestamp with time zone,
    last_access timestamp with time zone
);


--
-- Name: session_snapshots_id_seq; Type: SEQUENCE; Schema: iam_audit; Owner: -
--

CREATE SEQUENCE iam_audit.session_snapshots_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: session_snapshots_id_seq; Type: SEQUENCE OWNED BY; Schema: iam_audit; Owner: -
--

ALTER SEQUENCE iam_audit.session_snapshots_id_seq OWNED BY iam_audit.session_snapshots.id;


--
-- Name: access_events id; Type: DEFAULT; Schema: iam_audit; Owner: -
--

ALTER TABLE ONLY iam_audit.access_events ALTER COLUMN id SET DEFAULT nextval('iam_audit.access_events_id_seq'::regclass);


--
-- Name: provisioning_log id; Type: DEFAULT; Schema: iam_audit; Owner: -
--

ALTER TABLE ONLY iam_audit.provisioning_log ALTER COLUMN id SET DEFAULT nextval('iam_audit.provisioning_log_id_seq'::regclass);


--
-- Name: session_snapshots id; Type: DEFAULT; Schema: iam_audit; Owner: -
--

ALTER TABLE ONLY iam_audit.session_snapshots ALTER COLUMN id SET DEFAULT nextval('iam_audit.session_snapshots_id_seq'::regclass);


--
-- Name: access_events access_events_pkey; Type: CONSTRAINT; Schema: iam_audit; Owner: -
--

ALTER TABLE ONLY iam_audit.access_events
    ADD CONSTRAINT access_events_pkey PRIMARY KEY (id);


--
-- Name: provisioning_log provisioning_log_pkey; Type: CONSTRAINT; Schema: iam_audit; Owner: -
--

ALTER TABLE ONLY iam_audit.provisioning_log
    ADD CONSTRAINT provisioning_log_pkey PRIMARY KEY (id);


--
-- Name: session_snapshots session_snapshots_pkey; Type: CONSTRAINT; Schema: iam_audit; Owner: -
--

ALTER TABLE ONLY iam_audit.session_snapshots
    ADD CONSTRAINT session_snapshots_pkey PRIMARY KEY (id);


--
-- Name: idx_access_events_time; Type: INDEX; Schema: iam_audit; Owner: -
--

CREATE INDEX idx_access_events_time ON iam_audit.access_events USING btree (event_time);


--
-- Name: idx_access_events_type; Type: INDEX; Schema: iam_audit; Owner: -
--

CREATE INDEX idx_access_events_type ON iam_audit.access_events USING btree (event_type);


--
-- Name: idx_access_events_username; Type: INDEX; Schema: iam_audit; Owner: -
--

CREATE INDEX idx_access_events_username ON iam_audit.access_events USING btree (username);


--
-- Name: idx_provisioning_target; Type: INDEX; Schema: iam_audit; Owner: -
--

CREATE INDEX idx_provisioning_target ON iam_audit.provisioning_log USING btree (target_username);


--
-- PostgreSQL database dump complete
--


