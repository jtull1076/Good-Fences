-- Fayetteville property watch: database setup.
-- Paste this whole file into Supabase -> SQL Editor -> New query -> Run.
-- Safe to re-run.

-- ---------------------------------------------------------------------------
-- Who may sign up. Add your neighbors' emails here (lowercase).
-- ---------------------------------------------------------------------------
create table if not exists public.allowed_emails (
  email text primary key check (email = lower(email))
);

-- One row per person who has signed in.
create table if not exists public.profiles (
  id uuid primary key references auth.users on delete cascade,
  email text not null,
  monthly_digest boolean not null default true,
  created_at timestamptz not null default now()
);

-- Each address is stored once, however many people watch it.
create table if not exists public.watched_addresses (
  id bigint generated always as identity primary key,
  address text not null unique,          -- FULLADD from the city's EnerGov address layer
  lat double precision,
  lng double precision,
  record_count integer,
  last_records jsonb,                    -- last search results (written by the checker)
  last_checked_at timestamptz,
  last_changed_at timestamptz,
  created_at timestamptz not null default now()
);

-- Who watches what.
create table if not exists public.subscriptions (
  user_id uuid not null references public.profiles on delete cascade,
  address_id bigint not null references public.watched_addresses on delete cascade,
  created_at timestamptz not null default now(),
  primary key (user_id, address_id)
);

-- History of detected changes (used for the monthly summary and the page).
create table if not exists public.change_log (
  id bigint generated always as identity primary key,
  address_id bigint not null references public.watched_addresses on delete cascade,
  changed_at timestamptz not null default now(),
  summary text not null
);
create index if not exists change_log_addr_time on public.change_log (address_id, changed_at desc);

-- ---------------------------------------------------------------------------
-- Sign-up gate: only allowlisted emails can create an account.
-- ---------------------------------------------------------------------------
create or replace function public.check_allowlist()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  if not exists (select 1 from public.allowed_emails where email = lower(new.email)) then
    raise exception 'This email is not on the invite list.';
  end if;
  return new;
end $$;

drop trigger if exists on_auth_user_created on auth.users;   -- old name, if present
drop trigger if exists check_allowlist on auth.users;
create trigger check_allowlist
  before insert on auth.users
  for each row execute function public.check_allowlist();

create or replace function public.create_profile()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, email) values (new.id, lower(new.email))
  on conflict (id) do nothing;
  return new;
end $$;

drop trigger if exists on_auth_user_created_profile on auth.users;
drop trigger if exists create_profile on auth.users;
create trigger create_profile
  after insert on auth.users
  for each row execute function public.create_profile();

-- ---------------------------------------------------------------------------
-- Row-level security: people only see their own data. The checker uses the
-- service-role key, which bypasses these rules.
-- ---------------------------------------------------------------------------
alter table public.allowed_emails    enable row level security;
alter table public.profiles          enable row level security;
alter table public.watched_addresses enable row level security;
alter table public.subscriptions     enable row level security;
alter table public.change_log        enable row level security;

drop policy if exists "own profile read" on public.profiles;
create policy "own profile read" on public.profiles
  for select using (id = auth.uid());

drop policy if exists "own profile update" on public.profiles;
create policy "own profile update" on public.profiles
  for update using (id = auth.uid()) with check (id = auth.uid());

drop policy if exists "own subscriptions read" on public.subscriptions;
create policy "own subscriptions read" on public.subscriptions
  for select using (user_id = auth.uid());

drop policy if exists "watched addresses read" on public.watched_addresses;
create policy "watched addresses read" on public.watched_addresses
  for select using (exists (
    select 1 from public.subscriptions s
    where s.address_id = watched_addresses.id and s.user_id = auth.uid()));

drop policy if exists "change log read" on public.change_log;
create policy "change log read" on public.change_log
  for select using (exists (
    select 1 from public.subscriptions s
    where s.address_id = change_log.address_id and s.user_id = auth.uid()));

-- Only the profile's monthly_digest flag may be changed from the page.
revoke update on public.profiles from authenticated;
grant update (monthly_digest) on public.profiles to authenticated;

-- ---------------------------------------------------------------------------
-- Adding / removing addresses goes through these functions (no direct writes).
-- ---------------------------------------------------------------------------
create or replace function public.watch_address(p_address text, p_lat double precision, p_lng double precision)
returns bigint language plpgsql security definer set search_path = public as $$
declare
  v_id bigint;
  v_addr text := upper(trim(regexp_replace(p_address, '\s+', ' ', 'g')));
begin
  if auth.uid() is null then raise exception 'Not signed in'; end if;
  if length(v_addr) < 5 or length(v_addr) > 120 then raise exception 'Invalid address'; end if;
  if (select count(*) from subscriptions where user_id = auth.uid()) >= 25 then
    raise exception 'Limit of 25 addresses per person';
  end if;

  insert into watched_addresses (address, lat, lng) values (v_addr, p_lat, p_lng)
  on conflict (address) do update set address = excluded.address
  returning id into v_id;

  insert into subscriptions (user_id, address_id) values (auth.uid(), v_id)
  on conflict do nothing;
  return v_id;
end $$;

create or replace function public.unwatch_address(p_address_id bigint)
returns void language plpgsql security definer set search_path = public as $$
begin
  if auth.uid() is null then raise exception 'Not signed in'; end if;
  delete from subscriptions where user_id = auth.uid() and address_id = p_address_id;
  -- Drop the address entirely once nobody is watching it.
  delete from watched_addresses w
  where w.id = p_address_id
    and not exists (select 1 from subscriptions s where s.address_id = w.id);
end $$;

revoke all on function public.watch_address(text, double precision, double precision) from public, anon;
revoke all on function public.unwatch_address(bigint) from public, anon;
grant execute on function public.watch_address(text, double precision, double precision) to authenticated;
grant execute on function public.unwatch_address(bigint) to authenticated;

-- ---------------------------------------------------------------------------
-- Add your invite list (edit and run separately whenever someone joins):
-- insert into public.allowed_emails (email) values
--   ('you@example.com'),
--   ('neighbor@example.com')
-- on conflict do nothing;
-- ---------------------------------------------------------------------------
