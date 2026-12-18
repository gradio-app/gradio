// Preserve the app's mount path. An explicit empty prefix serves routes at the app root.
export function api_root_url(root: string, api_prefix = "/gradio_api"): string {
	const prefix = api_prefix.replace(/^\/+|\/+$/g, "");
	return root.replace(/\/+$/, "") + (prefix ? "/" + prefix : "");
}
