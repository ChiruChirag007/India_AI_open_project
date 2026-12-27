create table public.group_orders (
  id uuid primary key default gen_random_uuid(),
  host_user_id uuid not null references public.profiles(user_id) on delete cascade,
  invite_hash text not null unique,
  restaurant_id text references public.restaurants(id),
  status text not null default 'OPEN' check (status in ('OPEN', 'PLACED', 'CANCELLED')),
  version integer not null default 1 check (version > 0),
  placed_order_id uuid references public.orders(id),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  check (expires_at > created_at)
);

create table public.group_order_members (
  group_order_id uuid not null references public.group_orders(id) on delete cascade,
  user_id uuid not null references public.profiles(user_id) on delete cascade,
  joined_at timestamptz not null default now(),
  primary key (group_order_id, user_id)
);

create table public.group_order_items (
  group_order_id uuid not null,
  user_id uuid not null,
  dish_id text not null references public.dishes(id),
  quantity integer not null check (quantity > 0),
  created_at timestamptz not null default now(),
  primary key (group_order_id, user_id, dish_id),
  foreign key (group_order_id, user_id)
    references public.group_order_members(group_order_id, user_id) on delete cascade
);

create table public.group_confirmation_tokens (
  id uuid primary key default gen_random_uuid(),
  group_order_id uuid not null references public.group_orders(id) on delete cascade,
  group_version integer not null check (group_version > 0),
  total_paise integer not null check (total_paise >= 0),
  expires_at timestamptz not null,
  consumed_at timestamptz,
  created_at timestamptz not null default now(),
  check (expires_at > created_at)
);

create index group_orders_host_created_idx
  on public.group_orders(host_user_id, created_at desc);
create index group_order_members_user_idx
  on public.group_order_members(user_id, joined_at desc);
create index group_order_items_dish_idx
  on public.group_order_items(group_order_id, dish_id);
create index group_confirmation_tokens_group_idx
  on public.group_confirmation_tokens(group_order_id);

alter table public.group_orders enable row level security;
alter table public.group_order_members enable row level security;
alter table public.group_order_items enable row level security;
alter table public.group_confirmation_tokens enable row level security;

revoke all on public.group_orders, public.group_order_members,
  public.group_order_items, public.group_confirmation_tokens
  from anon, authenticated;
