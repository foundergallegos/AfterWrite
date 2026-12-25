CREATE TABLE customers (
  id serial PRIMARY KEY,
  name text NOT NULL,
  email text UNIQUE NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE ROLE verifier LOGIN PASSWORD 'verifier_pw';
GRANT CONNECT ON DATABASE demo TO verifier;
GRANT USAGE ON SCHEMA public TO verifier;
GRANT SELECT ON customers TO verifier;