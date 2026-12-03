def test_frontend_mount_preserves_api_and_serves_assets(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    for asset in ["/app.js", "/styles.css"]:
        assert client.get(asset).status_code == 200
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/auth/me").status_code == 401
    assert client.get("/docs").status_code == 200
