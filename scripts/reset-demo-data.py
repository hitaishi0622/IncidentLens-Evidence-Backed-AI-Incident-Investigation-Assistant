from sample_app.fixture_store import write_fixture_files


if __name__ == "__main__":
    for fixture_path in write_fixture_files():
        print(f"Generated {fixture_path}")
