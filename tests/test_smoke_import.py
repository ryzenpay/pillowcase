import pillowcase


def test_package_exposes_version():
    assert isinstance(pillowcase.__version__, str)
    assert pillowcase.__version__
