# Words

`en.json` holds every word Stitcharr shows. Edit it, then rebuild the app.

- `{name}` is filled in by the app: keep it, and move it wherever the sentence needs it.
- A few entries have `"one"` and `"other"` forms, for counts. Other languages may add
  `"few"`, `"many"`, `"zero"` or `"two"`.
- Some entries contain `<b>`, `<a>` or `<br>`. Keep the tags around the matching words.

## Adding a language

Copy `en.json` to the language's two-letter code, such as `fr.json`, and translate the
values, not the keys. Anything left out is shown in English. The apps follow the device's
language and the website follows the browser's. Set `STITCHARR_LANG=fr` to try one on a computer.
