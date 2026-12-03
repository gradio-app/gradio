import { BROKEN_CONNECTION_MSG } from "../constants";
import type { PostResponse } from "../types";
import { Client } from "..";

export async function post_data(
	this: Client,
	url: string,
	body: unknown,
	additional_headers?: any,
	keepalive = false,
	signal?: AbortSignal
): Promise<[PostResponse, number]> {
	const headers: {
		Authorization?: string;
		"Content-Type": "application/json";
	} = { "Content-Type": "application/json" };
	if (this.options.token) {
		headers.Authorization = `Bearer ${this.options.token}`;
	}
	try {
		var response = await this.fetch(url, {
			method: "POST",
			body: JSON.stringify(body),
			headers: { ...headers, ...additional_headers },
			credentials: this.options.credentials ?? "same-origin",
			keepalive,
			signal
		});
	} catch (e) {
		return [{ error: BROKEN_CONNECTION_MSG }, 500];
	}
	let output: PostResponse;
	let status: number;
	try {
		output = await response.json();
		status = response.status;
	} catch (e) {
		output = { error: `Could not parse server response: ${e}` };
		// An error page from a proxy in front of the app is not JSON
		status = response.ok ? 500 : response.status;
	}
	return [output, status];
}
