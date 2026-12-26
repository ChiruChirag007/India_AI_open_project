-- Existing evaluation profiles can remain unnamed.
alter table public.profiles add column if not exists display_name text
  check (display_name is null or char_length(btrim(display_name)) between 1 and 100);
