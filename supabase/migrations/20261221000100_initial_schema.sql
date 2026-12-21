-- Twiggy Genie commerce data model
create table public.profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  city text not null,
  address text,
  latitude double precision check (latitude between -90 and 90),
  longitude double precision check (longitude between -180 and 180),
  diet text not null check (diet in ('veg', 'jain', 'eggetarian', 'nonveg')),
  allergens text[] not null default '{}',
  default_budget_paise integer not null check (default_budget_paise > 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- IDs match the supplied dataset (for example R001 and D0001).
create table public.restaurants (
  id text primary key,
  name text not null,
  city text not null,
  cuisine text not null,
  description text not null default '',
  lat double precision check (lat between -90 and 90),
  lng double precision check (lng between -180 and 180),
  rating numeric(2,1) not null check (rating between 0 and 5),
  open_hours text,
  is_open boolean not null,
  price_band integer not null check (price_band between 1 and 4),
  created_at timestamptz not null default now()
);

create table public.dishes (
  id text primary key,
  restaurant_id text not null references public.restaurants(id),
  name text not null,
  veg_type text not null check (veg_type in ('veg', 'egg', 'nonveg')),
  jain_friendly boolean not null,
  spice_level integer not null check (spice_level between 1 and 5),
  allergens text[], -- NULL means unknown, empty means no allergens listed in source.
  price_paise integer not null check (price_paise >= 0),
  prep_minutes integer not null check (prep_minutes >= 0),
  rating numeric(2,1) not null check (rating between 0 and 5),
  available boolean not null default true
);

create table public.carts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null unique references public.profiles(user_id) on delete cascade,
  restaurant_id text references public.restaurants(id),
  version integer not null default 1 check (version > 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.cart_items (
  id uuid primary key default gen_random_uuid(),
  cart_id uuid not null references public.carts(id) on delete cascade,
  dish_id text not null references public.dishes(id),
  quantity integer not null check (quantity > 0),
  unique (cart_id, dish_id)
);

create table public.orders (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(user_id),
  restaurant_id text not null references public.restaurants(id),
  total_paise integer not null check (total_paise >= 0),
  status text not null default 'PLACED' check (status in
    ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')),
  delivery_address text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.order_items (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references public.orders(id) on delete cascade,
  dish_id text not null references public.dishes(id),
  dish_name text not null,
  unit_price_paise integer not null check (unit_price_paise >= 0),
  quantity integer not null check (quantity > 0)
);

create table public.confirmation_tokens (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(user_id) on delete cascade,
  cart_id uuid not null references public.carts(id) on delete cascade,
  cart_version integer not null check (cart_version > 0),
  total_paise integer not null check (total_paise >= 0),
  expires_at timestamptz not null,
  consumed_at timestamptz,
  created_at timestamptz not null default now(),
  check (expires_at > created_at)
);

create table public.order_events (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references public.orders(id) on delete cascade,
  status text not null check (status in
    ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')),
  created_at timestamptz not null default now()
);

create index restaurants_city_idx on public.restaurants(city);
create index dishes_restaurant_idx on public.dishes(restaurant_id);
create index orders_user_created_idx on public.orders(user_id, created_at desc);
create index order_items_order_idx on public.order_items(order_id);
create index order_events_order_idx on public.order_events(order_id, created_at);
create index confirmation_tokens_cart_idx on public.confirmation_tokens(cart_id);
