-- Jelyx Market (market.jelyx.app): teachers sell their own digital material. Only the backend touches these
-- tables (RLS on, no policies). Design: docs/superpowers/specs/2026-11-29-jelyx-market-design.md

create table public.market_shops (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null unique references public.profiles (id) on delete cascade,
  handle text not null unique check (handle ~ '^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$'),
  name text not null check (char_length(name) between 2 and 60),
  bio text not null default '' check (char_length(bio) <= 280),
  country text not null default 'MX' check (country ~ '^[A-Z]{2}$'),
  currency text not null default 'mxn' check (currency in ('mxn', 'eur', 'usd')),
  subjects text[] not null default '{}',
  accent text not null default 'violet' check (accent in ('violet', 'coral', 'mint', 'sky', 'sun', 'rose')),
  avatar_key text,                       -- market-public bucket
  links jsonb not null default '{}',     -- {instagram, tiktok, facebook, web}
  stripe_account_id text unique,         -- Connect Express
  payouts_enabled boolean not null default false,
  details_submitted boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create trigger market_shops_set_updated_at before update on public.market_shops
  for each row execute function public.set_updated_at();
alter table public.market_shops enable row level security;

-- array_to_string is only stable; the search column needs an immutable join.
create function public.market_words(text[]) returns text language sql immutable parallel safe
as $$ select array_to_string($1, ' ') $$;

create table public.market_products (
  id uuid primary key default gen_random_uuid(),
  shop_id uuid not null references public.market_shops (id) on delete cascade,
  slug text not null check (slug ~ '^[a-z0-9-]{1,80}$'),
  -- processing: the file is being read; draft: ready for the teacher to check; published; held: the automatic
  -- review found something a person must look at; removed: taken down (by her or by us).
  status text not null default 'processing'
    check (status in ('uploading', 'processing', 'draft', 'published', 'held', 'removed')),
  title text not null default '' check (char_length(title) <= 120),
  description text not null default '' check (char_length(description) <= 4000),
  grades text[] not null default '{}',
  subjects text[] not null default '{}',
  resource_type text not null default 'worksheet',
  language text not null default 'es',
  price_cents integer not null default 0 check (price_cents >= 0 and price_cents <= 10000000),
  currency text not null default 'mxn' check (currency in ('mxn', 'eur', 'usd')),
  file_key text,                          -- market-files (private)
  file_name text not null default '',
  file_size bigint not null default 0,
  file_type text not null default 'application/pdf',
  file_sha256 text,
  page_count integer,
  cover_key text,                         -- market-public
  preview_keys text[] not null default '{}',
  suggested_price_cents integer,
  review jsonb,                           -- {verdict: ok|hold, reasons: [...]} from the automatic review
  sales_count integer not null default 0,
  published_at timestamptz,
  search tsvector generated always as (
    setweight(to_tsvector('spanish', coalesce(title, '')), 'A') ||
    setweight(to_tsvector('spanish', public.market_words(subjects || grades)), 'B') ||
    setweight(to_tsvector('spanish', coalesce(description, '')), 'C')) stored,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (shop_id, slug)
);
create trigger market_products_set_updated_at before update on public.market_products
  for each row execute function public.set_updated_at();
create index market_products_search_idx on public.market_products using gin (search);
create index market_products_published_idx on public.market_products (published_at desc) where status = 'published';
create index market_products_sha_idx on public.market_products (file_sha256);
alter table public.market_products enable row level security;

create table public.market_orders (
  id uuid primary key default gen_random_uuid(),
  product_id uuid not null references public.market_products (id) on delete restrict,
  shop_id uuid not null references public.market_shops (id) on delete restrict,
  buyer_email text not null,
  amount_cents integer not null,
  currency text not null,
  status text not null default 'pending' check (status in ('pending', 'paid', 'refunded')),
  stripe_session_id text unique,
  stripe_payment_intent text,
  stripe_charge_id text,
  stripe_fee_cents integer,               -- Stripe's real fee, from the balance transaction
  platform_fee_cents integer,             -- our 12%
  seller_cents integer,                   -- what the teacher gets
  download_token text not null unique,
  downloads integer not null default 0,
  paid_at timestamptz,
  created_at timestamptz not null default now()
);
create index market_orders_email_idx on public.market_orders (lower(buyer_email));
create index market_orders_shop_idx on public.market_orders (shop_id, created_at desc);
alter table public.market_orders enable row level security;

-- What we owe each teacher and what reached her Stripe account. A paid order owes; a transfer pays it.
create table public.market_transfers (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null unique references public.market_orders (id) on delete restrict,
  shop_id uuid not null references public.market_shops (id) on delete restrict,
  amount_cents integer not null,
  currency text not null,
  status text not null default 'owed' check (status in ('owed', 'sent', 'reversed')),
  stripe_transfer_id text unique,
  sent_at timestamptz,
  created_at timestamptz not null default now()
);
create index market_transfers_owed_idx on public.market_transfers (shop_id) where status = 'owed';
alter table public.market_transfers enable row level security;

create table public.market_reports (
  id uuid primary key default gen_random_uuid(),
  product_id uuid not null references public.market_products (id) on delete cascade,
  email text,
  reason text not null check (reason in ('copyright', 'copied', 'inappropriate', 'broken', 'other')),
  details text not null default '' check (char_length(details) <= 2000),
  status text not null default 'open' check (status in ('open', 'resolved', 'dismissed')),
  created_at timestamptz not null default now()
);
alter table public.market_reports enable row level security;

-- Market's own small queue (reading an uploaded file), claimed by the same worker as the tomes.
create table public.market_tasks (
  id uuid primary key default gen_random_uuid(),
  kind text not null check (kind in ('analyze')),
  product_id uuid not null references public.market_products (id) on delete cascade,
  status text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed')),
  attempts smallint not null default 0,
  run_after timestamptz not null default now(),
  locked_at timestamptz,
  error text,
  created_at timestamptz not null default now()
);
create index market_tasks_queued_idx on public.market_tasks (run_after) where status = 'queued';
alter table public.market_tasks enable row level security;

-- Files that are sold: private, served only through signed URLs after a purchase.
insert into storage.buckets (id, name, public, file_size_limit)
values ('market-files', 'market-files', false, 209715200)
on conflict (id) do nothing;
-- Covers, sample pages and avatars: public, unguessable keys.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('market-public', 'market-public', true, 10485760, array['image/png', 'image/jpeg', 'image/webp'])
on conflict (id) do nothing;
