# Supplied legal documents

Author: Mehzabeen Malik

Copies of legal documents that McKesson supplies, for documents the portal can't read from
McKesson.com like the Terms of Use. The Privacy Notice is one: McKesson.com draws it in the browser
from OneTrust, so its text isn't in the page.

## Adding McKesson's copy

1. Save the copy McKesson supplies as `<slug>.html` here, e.g. `privacy-notice.html`. A whole page
   or just the notice's HTML both work. The BFF uses the page's `div.rich-text`, `<main>`,
   `<article>` or `<body>`, in that order. The title is the `<h1>` (else `<title>`). The date is a
   "Last updated: …" or "Effective date: …" line before the first heading. Sections start at each
   `<h2>`–`<h6>`, or at a paragraph that is only bold text.
2. Bring the document into the portal: set `VITE_LEGAL_EXTERNAL_DOCUMENTS=none` (or drop the slug
   from its list) in the customer app, so its links open `/legal/<slug>` instead of McKesson.com.

The BFF keeps only paragraphs, emphasis, lists, tables and links, and caches the result for
`LEGAL_CACHE_SECONDS`. Restart it, or wait for the cache to expire, after replacing a file.

If McKesson publishes the copy somewhere instead (a CMS entry or an HTML export), set
`LEGAL_PRIVACY_NOTICE_URL` to it (https). Use `LEGAL_PRIVACY_NOTICE_FILE` for a file kept
elsewhere. A file wins over a URL.
