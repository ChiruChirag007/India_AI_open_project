from inspect_data import inspect_seed_data


def main() -> None:
    counts = inspect_seed_data()
    summary = ", ".join(f"{filename}: {count}" for filename, count in counts.items())
    print(f"Seed data validated (no database writes performed): {summary}")


if __name__ == "__main__":
    main()
