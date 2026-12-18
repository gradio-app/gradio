# How to add support for more languages

We would love to support more languages for Gradio 🌎

To add your language, do the following steps:

1. Create a new json file in this directory
2. Name the file after the language code (Here's a list: http://4umi.com/web/html/languagecodes.php)
3. Use [en.json](./en.json) as the reference for the core translations.
4. Add the launcher translations to [locales.json](../../../../client/js/src/launcher/locales.json), using the English entry for the set of keys.

After adding a language or changing shared strings, run `pnpm --dir client/js sync:launcher-locales` from the repository root. This copies the [shared labels](../../../../client/js/scripts/sync_launcher_locales.mjs) into the standalone client and preserves launcher-specific translations. The client tests flag any differences between shared labels.
