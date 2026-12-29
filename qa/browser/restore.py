"""Offline acceptance scenario for a new document URL exposed after rendering."""

import asyncio
import base64
import os
import shutil
import tempfile

from app.browser_actor import view


async def scenario():
    if os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_OS") == "Linux":
        os.environ["CHROMIUM"] = shutil.which("google-chrome") or shutil.which(
            "google-chrome-stable"
        )
    page = "https://documents.example.org/rko"
    archive = "https://documents.example.org/2027/jan.pdf"
    seen = []

    async def get(url, kind):
        seen.append((url, kind))
        if url != page:
            return None
        html = """<!doctype html><meta charset=utf-8><h1>Тарифы</h1>
        <script>
        setTimeout(()=>{
         const a=document.createElement('a');a.href='/2027/jan.pdf';a.textContent='Новая редакция';
         document.body.append(a);
        },80)
        </script>"""
        return dict(
            type="text/html; charset=utf-8",
            status=200,
            data=base64.b64encode(html.encode()).decode(),
        )

    with tempfile.TemporaryDirectory() as tmp:
        result = await view(
            dict(domains=["documents.example.org"], pages=[page]), get, tmp
        )
    assert seen and seen[0] == (page, "Document"), seen
    assert result["pages"] and result["pages"][0]["links"] == [
        [archive, "Новая редакция"]
    ], result
    print("Browser Use · найдена новая ссылка из динамического раздела документов")


if __name__ == "__main__":
    asyncio.run(scenario())
