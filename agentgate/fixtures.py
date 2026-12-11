import uuid
from .core import ACTION, REPO

DEFAULT_TITLE = "Add an example of explicit approval"
DEFAULT_BODY = "Document the approved scope in the demo README.\nThis is a local mock issue."


def payload(title=DEFAULT_TITLE, body=DEFAULT_BODY, repo=REPO):
    return {"op": ACTION, "repo": repo, "title": title, "body": body, "nonce": uuid.uuid4().hex}


