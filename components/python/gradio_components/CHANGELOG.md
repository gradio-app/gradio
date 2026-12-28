# gradio_components

## 7.0.0-dev.1

### Features

- [#14114](https://github.com/gradio-app/gradio/pull/14114) [`65cf50d`](https://github.com/gradio-app/gradio/commit/65cf50d13f4264d5f7f00aa828fab4d2a4521186) - Upgrade `ty` to `1.0.0`.  Thanks @abidlabs!
- [#13965](https://github.com/gradio-app/gradio/pull/13965) [`13250d5`](https://github.com/gradio-app/gradio/commit/13250d53bf71ef3077b9b6e318d2295de1bb8f87) - Stream audio and video over WebRTC with `transport=`, each stream waiting its turn in the queue.  Thanks @hysts!
- [#14079](https://github.com/gradio-app/gradio/pull/14079) [`d5d75b1`](https://github.com/gradio-app/gradio/commit/d5d75b13c8264fffeb25edc1b2f5932aeb1aa20d) - Add a fullscreen button to ImageEditor, Sketchpad and Paint.  Thanks @dawoodkhan82!
- [#14082](https://github.com/gradio-app/gradio/pull/14082) [`08a0e72`](https://github.com/gradio-app/gradio/commit/08a0e720e113f2a3e804dcf3db69ede0174dc432) - Move components to a separate gradio_components package behind gradio[components].  Thanks @abidlabs!
- [#14088](https://github.com/gradio-app/gradio/pull/14088) [`e50bf71`](https://github.com/gradio-app/gradio/commit/e50bf71b58d00917affd92822de7341ddfb5fe12) - Replace the footer with a corner launcher on Blocks and gr.Server apps.  Thanks @dawoodkhan82!
- [#14111](https://github.com/gradio-app/gradio/pull/14111) [`17638c6`](https://github.com/gradio-app/gradio/commit/17638c666aa6258b87cdf32f571997a215760e41) - Apply the configured timezone to "now" values in gr.DateTime.  Thanks @hysts!

### Fixes

- [#14149](https://github.com/gradio-app/gradio/pull/14149) [`5104bfd`](https://github.com/gradio-app/gradio/commit/5104bfdfdcba36f086c56f855f4c584054e36e61) - Run `.then()` steps after the preceding event fails.  Thanks @hysts!
- [#14160](https://github.com/gradio-app/gradio/pull/14160) [`2f95531`](https://github.com/gradio-app/gradio/commit/2f95531d42512a5f9ac4e56b7e30bbc64b7373d6) - Retry and Undo only the last user message in gr.ChatInterface.  Thanks @hysts!
- [#14147](https://github.com/gradio-app/gradio/pull/14147) [`c7365f6`](https://github.com/gradio-app/gradio/commit/c7365f6ad4fb45482a60671b4bf49257503f37ff) - Pass file paths to the ChatInterface function on retry, as on submit.  Thanks @hysts!
- [#14162](https://github.com/gradio-app/gradio/pull/14162) [`4fea067`](https://github.com/gradio-app/gradio/commit/4fea06792e2dbb55ac9681c3be5bef933bc0f47a) - Cache `gr.ChatInterface` examples the same way a submit stores them.  Thanks @hysts!