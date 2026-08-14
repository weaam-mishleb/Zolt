# `.well-known/`

Files here are served from the site root, unmodified. Anything in `public/` is
copied verbatim into `dist/`, dot-directories included — verified, because some
bundlers silently skip them.

## Sign in with Apple — domain verification

Apple will not enable a Services ID until it has fetched a file it generates
and confirmed the domain is yours. To do that:

1. Apple Developer → Certificates, IDs & Profiles → Identifiers → your
   **Services ID** → Configure → add the domain, then **Download** the
   association file.
2. Drop it in this directory, named exactly:

       apple-developer-domain-association.txt

3. Deploy, then confirm it is reachable and is the file itself — not the SPA's
   HTML:

       curl -i https://<your-domain>/.well-known/apple-developer-domain-association.txt

4. Back in the Apple console, press **Verify**.

Two things that look like they would break this and do not:

- **The catch-all rewrite in `vercel.json`** (`/(.*)` → `/index.html`) does not
  shadow this file. Vercel's own wording: "precedence is given to the
  filesystem prior to rewrites being applied." A real file wins.
- **No trailing-slash or casing variation.** Apple requests this exact path.

Do not commit a placeholder at that filename. Apple fetches the real path, and
a stub there fails verification in a way that reads like a serving problem
rather than a missing file.
