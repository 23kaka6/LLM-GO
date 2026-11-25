def test_packages_import():
    import app
    import go_engine
    assert go_engine.__doc__ is not None