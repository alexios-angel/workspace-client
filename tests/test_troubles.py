"""When Google refuses, or the line breaks."""

import pytest
from stand_in import trouble

from workspace_client import ConnectionLost, NotSignedIn, Refused

LIMIT = trouble(403, "Slow down", "userRateLimitExceeded")


def test_an_error_is_in_googles_words(client):
    with pytest.raises(Refused, match=r"drive\.files\.get: Google answered 404: File not") as error:
        client.drive.files.get(fileId="nosuch")
    assert (error.value.status, error.value.reasons) == (404, ("notFound",))


@pytest.mark.parametrize(
    "first", [trouble(503), trouble(429), LIMIT, "lost"], ids=["503", "429", "limit", "lost"]
)
def test_a_call_that_reads_is_sent_again(client, google, pauses, first):
    google.troubles = [first, first]
    assert client.drive.files.list() == {"files": []}
    assert 1 <= pauses[0] <= 2 <= pauses[1] <= 3


def test_what_creates_is_sent_again_only_after_a_limit(client, google):
    google.troubles = [LIMIT]
    client.drive.files.create({"name": "one"})
    assert len(google.files) == 1
    google.troubles = [trouble(503)]
    with pytest.raises(Refused, match="503"):
        client.drive.files.create({"name": "two"})
    google.troubles = ["late"]
    with pytest.raises(ConnectionLost, match="may have happened or not"):
        client.drive.files.create({"name": "three"})
    assert [one["name"] for one in google.files.values()] == ["one", "three"]


def test_it_gives_up_after_a_minute(client, google, pauses):
    google.troubles = [trouble(500)] * 99
    with pytest.raises(Refused):
        client.drive.files.list()
    assert 60 < sum(pauses) < 70


def test_google_says_how_long_to_wait(client, google, pauses):
    google.troubles = [trouble(429, headers={"Retry-After": "40"})]
    client.drive.files.list()
    assert pauses == [40]


def test_other_errors_are_not_repeated(client, google, pauses):
    google.troubles = [trouble(403, "No.", "insufficientFilePermissions")]
    with pytest.raises(Refused, match=r"No\."):
        client.drive.files.list()
    assert pauses == []


@pytest.mark.parametrize(
    ("said", "words"),
    [
        (b"<html>Not here</html>", "Google answered 400"),
        ({"error": "bad", "error_description": "In short."}, "In short"),
        ({"error": {"message": "New.", "details": [{"reason": "NEW"}]}}, "New"),
    ],
)
def test_errors_in_other_shapes(client, google, said, words):
    google.troubles = [{"status": 400, "said": said}]
    with pytest.raises(Refused, match=words):
        client.drive.files.list()


def test_a_token_that_ended_cannot_be_renewed(client, google):
    google.tokens.clear()
    with pytest.raises(NotSignedIn, match="no longer works"):
        client.drive.files.list()


def test_a_long_wait_is_the_users_to_decide(client, google, pauses):
    google.troubles = [trouble(429, headers={"Retry-After": "86400"})]
    with pytest.raises(Refused, match="wants to be asked again in 1440 minutes"):
        client.drive.files.list()
    assert pauses == []
