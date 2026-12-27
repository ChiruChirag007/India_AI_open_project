alter table public.restaurants enable row level security;
alter table public.dishes enable row level security;

grant select on public.restaurants, public.dishes to anon;

drop policy if exists restaurants_public_read on public.restaurants;
drop policy if exists dishes_public_read on public.dishes;

create policy restaurants_public_read
  on public.restaurants
  for select
  to anon
  using (true);

create policy dishes_public_read
  on public.dishes
  for select
  to anon
  using (true);
