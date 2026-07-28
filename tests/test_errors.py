from pillowcase import errors


def test_config_error_shares_the_base():
    assert issubclass(errors.ConfigError, errors.PillowcaseError)


def test_exit_codes_are_distinct():
    codes = [errors.EXIT_OK, errors.EXIT_FAILED,
             errors.EXIT_CONFIG, errors.EXIT_INTERNAL]
    assert codes == [0, 1, 2, 3]
    assert len(set(codes)) == 4


# The invariant that unsupported files are never governed by continue_on_error
# is behavioural, not a class relationship — see
# test_runner.py::test_unsupported_ignores_continue_on_error.
