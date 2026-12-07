NEWSFLASH persistent READ marker fix

The homepage already calls GET /api/me/read-articles. This patch adds that missing endpoint to web.py, reading the visitor's existing visitor_articles records.

From your project directory, copy the patch here, then run:

  git apply --check web-read-marker.patch
  git apply web-read-marker.patch
  python -m py_compile web.py

Then restart the Flask app. Open an article with READ MORE, return to the homepage and refresh. The ✓ READ marker should remain.

If git apply --check fails, do not force it; send the error output.
