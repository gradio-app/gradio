export declare function get_zerogpu_origin(hostname: string): string | null;
export declare function with_timeout<T, F>(promise: Promise<T>, ms: number, fallback: F): Promise<T | F>;
export declare const ZEROGPU_HEADERS_TIMEOUT_MS = 5000;
/**
 * The visitor's ZeroGPU headers from the embedding HF page, so the Spaces proxy
 * attributes GPU usage to the visitor. Resolves with null outside a ZeroGPU-capable iframe.
 */
export declare function get_zerogpu_headers(): Promise<Record<string, string> | null>;
export declare function initialize_zerogpu_handshake(): void;
