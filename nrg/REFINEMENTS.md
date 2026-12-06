# Refinements list (Brian's requests while testing)

1. [done Dec 6] Status labels renamed: "Draft" -> "Not Transcribed", "Verified" -> "Transcribed" (pages, index badges, status filter). Internal values stay draft/verified; labels live in STATUS_LABELS in scripts/build.py.
2. [pending] Add a third status, "Transcribed, unverified" (new internal value, e.g. "unverified"), between "Not Transcribed" and "Transcribed". Use it for rows with a draft transcription Brian hasn't checked; add a badge colour (light and dark), a filter option, and a README note.
3. [pending] Hide the mouse cursor while the magnifier is showing over the document (cursor: none on the stage/images when the loupe is on; restore the normal or zoom-in cursor when the magnifier is off or the pointer leaves the scan).
4. [pending] People filter drop-down: sort by surname, shown as "Millirons, David". Handle suffixes (Jr., Sr., III), titles (Capt., Col., Dr., Gen.), initials ("J. McDonald" -> "McDonald, J."), Mc/Mac and particles, and single names (e.g. "Willoughby", enslaved people with given names only), which go under their one name. Optional sort_name override in the catalog/people data for odd cases.
