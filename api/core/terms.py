"""Which version of our Terms of Service and Privacy Policy is current.

Every user agrees to the current version: at signup (a required
checkbox), or, for anyone whose recorded version is older, on a one-time
"we've updated our terms" screen at their next sign-in. Bump this, in the
same PR, whenever either document changes materially. That is how we give
the notice before material changes that the Student Privacy Pledge and the
1EdTech rubric expect, and it records who agreed to what.

The value is the "last updated" date printed on both documents.
"""

TERMS_VERSION = "2026-12-01"
