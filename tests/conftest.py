from fastapi.testclient import TestClient


def login_gm(client: TestClient, name: str = "GM", passphrase: str = "gm-passphrase") -> TestClient:
    """Create the GM account (if needed) and log this client in as the GM."""
    accounts = client.app.state.campaign.accounts
    if accounts.gm() is None:
        accounts.set_gm(name, passphrase)
    res = client.post("/api/auth/login", json={"name": name, "passphrase": passphrase})
    assert res.status_code == 200, res.text
    return client
