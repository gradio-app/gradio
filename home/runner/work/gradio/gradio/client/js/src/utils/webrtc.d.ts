import type { Client } from "../client";
import type { GradioEvent, StreamTransport, SubmitIterable } from "../types";
/** A data channel control message, or a handler toast (gr.Info, gr.Warning, its error). */
export interface WebRTCControlMessage {
    type: string;
    data?: unknown;
    message?: string;
    title?: string | null;
    duration?: number | null;
    visible?: boolean;
}
/** Sends a signalling message (the offer or an ICE candidate). */
export type WebRTCOffer = (body: Record<string, unknown>) => Promise<Record<string, any> | undefined>;
/** A random id for a new stream. */
export declare function new_webrtc_id(): string;
export declare const WEBRTC_DISCONNECT_GRACE_MS = 5000;
export declare const WEBRTC_SLOW_CONNECT_MS = 10000;
export declare const TRACK_CHECK_MS = 1000;
export declare const TRACK_END_GRACE_MS = 5000;
/**
 * Calls `connected` once the connection is first up, `ended` when it closes
 * (or stays "disconnected" too long), `failed` on failure, `slow` if slow to connect.
 */
export declare function on_webrtc_connection_state(pc: RTCPeerConnection, { connected, ended, failed, slow }: {
    connected: () => void;
    ended: () => void;
    failed: () => void;
    slow?: () => void;
}): void;
export interface NegotiateOptions {
    pc: RTCPeerConnection;
    /** Sends the offer and the ICE candidates, e.g. `client.webrtc_offer`. */
    offer: WebRTCOffer;
    webrtc_id: string;
    /** Local media to send, or null when only receiving. */
    stream: MediaStream | null;
    /** The kinds of media to receive without sending them. */
    receive: ("video" | "audio")[];
    rtp_params?: Record<string, any>;
    /** Whether the server should mirror the frames, as a webcam preview is. */
    mirror?: boolean;
    /** Called once the data channel is open, to send to the server. */
    on_open?: (channel: RTCDataChannel) => void;
    on_message?: (msg: WebRTCControlMessage) => void;
    on_reject?: (response: Record<string, any>) => void;
}
/**
 * Opens the data channel, adds the tracks and negotiates an admitted stream.
 * Resolves with the server's answer once the remote description is set; the
 * caller watches the connection state for the actual connection.
 */
export declare function negotiate_webrtc({ pc, offer, webrtc_id, stream, receive, rtp_params, mirror, on_open, on_message, on_reject }: NegotiateOptions): Promise<Record<string, any>>;
/**
 * Closes the peer connection. With `stop_tracks` (the default), also stops
 * the local tracks it sends; leave them running when the caller owns them.
 * The transceivers stop at once and the connection closes 500 ms later, or
 * at once with `at_once` (a page being unloaded runs no more timers).
 */
export declare function close_webrtc(pc: RTCPeerConnection | null | undefined, { stop_tracks, at_once }?: {
    stop_tracks?: boolean;
    at_once?: boolean;
}): void;
/** Turns an offer rejection into a message for the user. */
export declare function webrtc_rejection_message(response: Record<string, any>): string;
/**
 * `submit()` of a `.stream(transport="webrtc")` event given a
 * MediaStream. The event's queue job carries the stream id in the media
 * slot; once its turn comes the media goes over a peer connection. The
 * remote media arrives as a data message with a MediaStream in the media
 * output's slot, the handler's toasts as log messages, and `send_chunk()`
 * sends new values of the other inputs over the data channel. A stream that
 * hands its slot over at its time limit (its event completes with
 * `stream_ended: false`, see `on_time_limit`) joins the queue again with a new
 * stream id and the same media, unless it only receives: the caller sees the
 * new wait in line, and not that completion.
 */
export declare function submit_over_webrtc(this: Client, endpoint: string | number, data: unknown[], transport: StreamTransport, _event_data?: unknown, trigger_id?: number | null, all_events?: boolean, param_names?: string[], additional_headers?: Record<string, string>): SubmitIterable<GradioEvent>;
