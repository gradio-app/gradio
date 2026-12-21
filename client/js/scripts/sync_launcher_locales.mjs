// The standalone client ships only the launcher strings. Keep shared labels
// in sync without importing Gradio's full translation catalogs into its bundle.
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { deepStrictEqual, ok } from "node:assert";

const core = new URL("../../../js/core/src/lang/", import.meta.url);
const target = new URL("../src/launcher/locales.json", import.meta.url);
const locales = JSON.parse(readFileSync(target, "utf8"));
const codes = readdirSync(core)
	.filter((file) => file.endsWith(".json"))
	.map((file) => file.slice(0, -5));

deepStrictEqual(
	Object.keys(locales).sort(),
	codes.sort(),
	"Keep the launcher languages in client/js/src/launcher/locales.json in sync with js/core/src/lang."
);

const stale = [];
for (const code of codes) {
	const lang = JSON.parse(
		readFileSync(new URL(code + ".json", core), "utf8").trim()
	);
	const labels = locales[code];
	const shared = {
		name: lang._name,
		api: lang.errors.use_via_api,
		mcp: lang.errors.use_via_api_or_mcp,
		gradio: lang.common.built_with_gradio,
		code: lang.code.code,
		error: lang.common.error,
		loading: lang.common.loading && lang.common.loading + "…",
		// Some catalogs don't yet have a translation for the Runs page.
		runs: lang.common.runs ?? labels.runs
	};
	for (const [key, value] of Object.entries(shared)) {
		ok(value, `Missing core translation for ${code}.${key}`);
		if (labels[key] !== value) stale.push(code + "." + key);
		labels[key] = value;
	}
}

if (process.argv.includes("--check")) {
	if (stale.length) {
		console.error("Outdated launcher translations:", stale.join(", "));
		console.error("Run pnpm --dir client/js sync:launcher-locales");
		process.exitCode = 1;
	}
} else {
	writeFileSync(target, JSON.stringify(locales, null, "\t") + "\n");
}
