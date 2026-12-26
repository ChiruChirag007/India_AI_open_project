-- The supplied dataset includes spice level 0.
alter table public.dishes drop constraint dishes_spice_level_check;
alter table public.dishes add constraint dishes_spice_level_check
  check (spice_level between 0 and 5);
