CREATE TABLE orders (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_name text NOT NULL,
    total_cents integer NOT NULL CHECK (total_cents > 0),
    status text NOT NULL CHECK (status IN ('PENDING','PAID','NEEDS_REVIEW','REJECTED')),
    created_at timestamptz NOT NULL,
    paid_at timestamptz,
    bank_reference text UNIQUE CHECK (bank_reference ~ '^[A-Z0-9][A-Z0-9._/-]{2,149}$'),
    confirmed_by text,
    rejected_by text,
    rejected_at timestamptz,
    origin text CHECK (origin IN ('public','admin')),
    mode text CHECK (mode IN ('services','custom')),
    original_cents integer,
    discount_type text CHECK (discount_type IN ('fixed','percent')),
    discount_value integer,
    discount_cents integer CHECK (discount_cents >= 0),
    issued_by text,
    CHECK (original_cents IS NULL OR original_cents = total_cents + discount_cents)
);

CREATE TABLE order_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id bigint NOT NULL REFERENCES orders(id),
    service_id text NOT NULL,
    service_name text NOT NULL,
    price_cents integer NOT NULL CHECK (price_cents > 0)
);

CREATE TABLE public_pix (
    order_id bigint PRIMARY KEY REFERENCES orders(id),
    key_hash TEXT UNIQUE NOT NULL,
    request_hash TEXT NOT NULL,
    txid TEXT UNIQUE NOT NULL,
    png bytea NOT NULL,
    payload TEXT
);

CREATE INDEX payment_history
ON orders(status, paid_at DESC, id DESC);

CREATE TABLE public_issues (
    bucket TEXT NOT NULL, issued_at double precision NOT NULL
);

CREATE TABLE admins (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL
);

CREATE TABLE login_failures (
    bucket TEXT NOT NULL,
    failed_at double precision NOT NULL,
    expires_at double precision NOT NULL
);

CREATE INDEX login_failures_bucket
ON login_failures(bucket, failed_at);

CREATE INDEX login_failures_expiry
ON login_failures(expires_at);

CREATE TABLE login_sessions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    admin_id bigint NOT NULL,
    token_hash TEXT UNIQUE NOT NULL,
    csrf_token TEXT NOT NULL,
    expires_at timestamptz NOT NULL,
    FOREIGN KEY (admin_id)
        REFERENCES admins(id)
);

CREATE INDEX items_by_order ON order_items(order_id);
CREATE INDEX issues_by_ip ON public_issues(bucket, issued_at);
CREATE INDEX issues_by_time ON public_issues(issued_at);
CREATE INDEX session_expiry ON login_sessions(expires_at);
CREATE INDEX pending_orders ON orders(id DESC) WHERE status IN ('PENDING','NEEDS_REVIEW');
