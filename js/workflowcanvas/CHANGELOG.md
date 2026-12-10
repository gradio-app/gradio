# @gradio/workflowcanvas

## 0.15.0-dev.1

### Features

- [#14049](https://github.com/gradio-app/gradio/pull/14049) [`c847c38`](https://github.com/gradio-app/gradio/commit/c847c385c21720a153227a876e7c335c5c427b60) - workflow: improve responsiveness.  Thanks @hannahblair!
- [#14037](https://github.com/gradio-app/gradio/pull/14037) [`ec06278`](https://github.com/gradio-app/gradio/commit/ec06278ed72e5eb73494a9d171ca851d553dc82a) - workflow: add embedded inference token.  Thanks @hannahblair!
- [#14066](https://github.com/gradio-app/gradio/pull/14066) [`2c85ef1`](https://github.com/gradio-app/gradio/commit/2c85ef186a65f5c503d1e1be8c5b0d7f0ba6ed1e) - workflow: use theme fonts and weights.  Thanks @hannahblair!
- [#14016](https://github.com/gradio-app/gradio/pull/14016) [`37d538e`](https://github.com/gradio-app/gradio/commit/37d538efb3e6089dad184009ab47c71ce80a93a3) - Make SSR mode the default when a patched Node is installed.  Thanks @dawoodkhan82!

### Fixes

- [#14020](https://github.com/gradio-app/gradio/pull/14020) [`ec6658f`](https://github.com/gradio-app/gradio/commit/ec6658fe10a240751cf956fad1f50e829c12ab0a) - workflow: handle max context length exceeding canvas token limit.  Thanks @hannahblair!

### Dependency updates

- @gradio/client@2.8.0-dev.1
- @gradio/statustracker@0.17.0-dev.0
- @gradio/utils@0.16.0-dev.0
- @gradio/atoms@0.27.0-dev.0
- @gradio/markdown@0.14.4-dev.0
- @gradio/model3d@0.19.3-dev.1

## 0.15.0-dev.0

### Features

- [#14017](https://github.com/gradio-app/gradio/pull/14017) [`ebccfcf`](https://github.com/gradio-app/gradio/commit/ebccfcf3194dd3cd132491a6bc35968f1321611a) - workflows: handle depth estimation.  Thanks @hannahblair!
- [#13972](https://github.com/gradio-app/gradio/pull/13972) [`d702b19`](https://github.com/gradio-app/gradio/commit/d702b19b8a6d7f2e8af6d7cd260c6e44af3e9433) - workflow: add masked setting on textboxes.  Thanks @hannahblair!

### Dependency updates

- @gradio/client@2.8.0-dev.0

## 0.15.0

### Features

- [#14050](https://github.com/gradio-app/gradio/pull/14050) [`fda8037`](https://github.com/gradio-app/gradio/commit/fda8037b83f316454e96201dfad96e50944f8547) - Use the visitor's own HF token for run history buckets.  Thanks @dawoodkhan82!
- [#14017](https://github.com/gradio-app/gradio/pull/14017) [`ebccfcf`](https://github.com/gradio-app/gradio/commit/ebccfcf3194dd3cd132491a6bc35968f1321611a) - workflows: handle depth estimation.  Thanks @hannahblair!
- [#13972](https://github.com/gradio-app/gradio/pull/13972) [`d702b19`](https://github.com/gradio-app/gradio/commit/d702b19b8a6d7f2e8af6d7cd260c6e44af3e9433) - workflow: add masked setting on textboxes.  Thanks @hannahblair!
- [#14057](https://github.com/gradio-app/gradio/pull/14057) [`ab27f92`](https://github.com/gradio-app/gradio/commit/ab27f920c293daeaec50fb1c3e21fac85e9fa308) - workflow: add 3d model node support.  Thanks @hannahblair!

### Dependency updates

- @gradio/client@2.8.0
- @gradio/model3d@0.20.0

## 0.14.0

### Features

- [#13966](https://github.com/gradio-app/gradio/pull/13966) [`4b58c80`](https://github.com/gradio-app/gradio/commit/4b58c80fd67fe42bd4c1b1533a1c825afb1a979d) - forward ZeroGPU X-IP-Token from gr.Workflow + stop reporting quota errors as GPU unavailable.  Thanks @hannahblair!
- [#13994](https://github.com/gradio-app/gradio/pull/13994) [`15199c0`](https://github.com/gradio-app/gradio/commit/15199c0faf5fa2a477ab9cf25178010ce8bc480e) - handle system clashing with browser scrolling in `gr.workflow`.  Thanks @hannahblair!
- [#13996](https://github.com/gradio-app/gradio/pull/13996) [`336590f`](https://github.com/gradio-app/gradio/commit/336590f061a3ee59ca9592e3c6675bad616e35eb) - workflow: ensure inline checkbox works.  Thanks @hannahblair!
- [#13971](https://github.com/gradio-app/gradio/pull/13971) [`b3c050c`](https://github.com/gradio-app/gradio/commit/b3c050c7d445a9d3d9ae5fd76adef8d5e6052874) - fit gr.workflow in full screen layouts.  Thanks @hannahblair!
- [#13963](https://github.com/gradio-app/gradio/pull/13963) [`3570032`](https://github.com/gradio-app/gradio/commit/35700328a4dbe4a96708ed891dc661db7102dae5) - ensure app/workflow toggle is visible in tall spaces.  Thanks @hannahblair!
- [#13970](https://github.com/gradio-app/gradio/pull/13970) [`c270f35`](https://github.com/gradio-app/gradio/commit/c270f35d91995d3f33b77b9504567d6d1c9b7216) - Don't flash the app view before showing a Workflow Space's owner the canvas.  Thanks @abidlabs!

### Dependency updates

- @gradio/statustracker@0.16.0
- @gradio/utils@0.15.0
- @gradio/client@2.7.2
- @gradio/markdown@0.14.3
- @gradio/atoms@0.26.3

## 0.13.0

### Features

- [#13893](https://github.com/gradio-app/gradio/pull/13893) [`0d59e5e`](https://github.com/gradio-app/gradio/commit/0d59e5e75824fa1b2317717bcb982ce3d77e95db) - Add an app view to gr.Workflow.  Thanks @abidlabs!
- [#13866](https://github.com/gradio-app/gradio/pull/13866) [`ef1a961`](https://github.com/gradio-app/gradio/commit/ef1a9612f595316c9a98620e332742bf52d58d9b) - gr.Workflow: "Run this node" now reuses up-to-date upstream results instead of re-executing the whole upstream subgraph (Shift+click forces a full re-run). Also keeps a node's completed state after a run, which makes the stale-outline indicator work beyond the first few seconds.  Thanks @yvrjsharma!

## 0.12.0

### Dependency updates

- @gradio/statustracker@0.15.4
- @gradio/client@2.7.1

## 0.12.0

### Features

- [#13840](https://github.com/gradio-app/gradio/pull/13840) [`aab9fcf`](https://github.com/gradio-app/gradio/commit/aab9fcf79ed77a5e5aeca8dd866b4ec94be08a70) - workflow: add styling to input nodes.  Thanks @hannahblair!
- [#13836](https://github.com/gradio-app/gradio/pull/13836) [`abf6825`](https://github.com/gradio-app/gradio/commit/abf6825e96f9f546fa8f9d8fb378c40ad967238e) - workflow: add pending node UI.  Thanks @hannahblair!
- [#13573](https://github.com/gradio-app/gradio/pull/13573) [`5ab610f`](https://github.com/gradio-app/gradio/commit/5ab610f1d376fc56169493495767144944ae0273) - workflow: add getting started templates.  Thanks @hannahblair!

### Dependency updates

- @gradio/utils@0.14.2
- @gradio/client@2.7.0

## 0.11.0

### Features

- [#13763](https://github.com/gradio-app/gradio/pull/13763) [`7e83999`](https://github.com/gradio-app/gradio/commit/7e839990a092c11e049db171c98ceba76896e6b1) - add server-side run history in HF Hub buckets.  Thanks @hannahblair!
- [#13783](https://github.com/gradio-app/gradio/pull/13783) [`f881a04`](https://github.com/gradio-app/gradio/commit/f881a0442658073dbf3a5b06779c1d7ad1d20869) - workflow: move delete button.  Thanks @hannahblair!
- [#13797](https://github.com/gradio-app/gradio/pull/13797) [`b7ce915`](https://github.com/gradio-app/gradio/commit/b7ce9157fdefe5bb92df0d74ec88c1048d87af00) - workflow: ensure text outputs stream.  Thanks @hannahblair!
- [#13794](https://github.com/gradio-app/gradio/pull/13794) [`44f8712`](https://github.com/gradio-app/gradio/commit/44f8712bfc11d53b714c9fc9b44cd7486a407777) - wf: delete button v2.  Thanks @hannahblair!
- [#13795](https://github.com/gradio-app/gradio/pull/13795) [`40dbb52`](https://github.com/gradio-app/gradio/commit/40dbb52f057d42a275a4e8a53fdfd133d3ec7d97) - workflow: improve mobile experience.  Thanks @hannahblair!
- [#13790](https://github.com/gradio-app/gradio/pull/13790) [`1e9b643`](https://github.com/gradio-app/gradio/commit/1e9b6434564b3329d56f0281de84a3192e0967f0) - workflow: node value meta + a markdown node type.  Thanks @abidlabs!
- [#13710](https://github.com/gradio-app/gradio/pull/13710) [`e7fd8f4`](https://github.com/gradio-app/gradio/commit/e7fd8f482027cdd76376fcb383cc5e6866bab5a9) - workflow: inference hardcoded endpoint improvements.  Thanks @hannahblair!

### Fixes

- [#13748](https://github.com/gradio-app/gradio/pull/13748) [`d37d528`](https://github.com/gradio-app/gradio/commit/d37d528ca1426062c7eead73008d111ebb63b036) - workflow: improve handling of `Any` output type.  Thanks @hannahblair!

### Dependency updates

- @gradio/client@2.6.0
- @gradio/atoms@0.26.2
- @gradio/utils@0.14.1

## 0.10.0

### Features

- [#13766](https://github.com/gradio-app/gradio/pull/13766) [`5824703`](https://github.com/gradio-app/gradio/commit/5824703d4cc2904adaaca4ea7b536800ccf6a358) - workflows: allow save as copy.  Thanks @hannahblair!
- [#13773](https://github.com/gradio-app/gradio/pull/13773) [`375335e`](https://github.com/gradio-app/gradio/commit/375335e60e2b4504a57f3eef0eb6bca3c7bb765a) - Keep workflow canvas layout per-viewer, and add undo/redo.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@2.5.1

## 0.9.0

### Features

- [#13754](https://github.com/gradio-app/gradio/pull/13754) [`a79d94a`](https://github.com/gradio-app/gradio/commit/a79d94a031ac08fed050582f3a12b20a0f092453) - workflow: fix oauth logic check.  Thanks @hannahblair!
- [#13753](https://github.com/gradio-app/gradio/pull/13753) [`b7ed7cf`](https://github.com/gradio-app/gradio/commit/b7ed7cf7e86382532d88c345118c12f72a31a377) - workflow: fix checkbox visibility.  Thanks @hannahblair!
- [#13715](https://github.com/gradio-app/gradio/pull/13715) [`e9dabaa`](https://github.com/gradio-app/gradio/commit/e9dabaa18afea53329cc99282f28c69c70e237c5) - Allow saving Workflow to the Space itself.  Thanks @hannahblair!

### Fixes

- [#13767](https://github.com/gradio-app/gradio/pull/13767) [`b6beeac`](https://github.com/gradio-app/gradio/commit/b6beeac899c0783303a974491fe4d3c3a26bfe60) - workflow: warn when a Space's OAuth app is missing the scopes the canvas needs.  Thanks @abidlabs!

## 0.8.1

### Features

- [#13750](https://github.com/gradio-app/gradio/pull/13750) [`e0f0790`](https://github.com/gradio-app/gradio/commit/e0f0790b6fbe591cfb6de968316596806f5b59dc) - Workflow: only inline app-owned files, and keep opened HTML off the app origin.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@2.5.0

## 0.8.0

### Features

- [#13632](https://github.com/gradio-app/gradio/pull/13632) [`a0800b9`](https://github.com/gradio-app/gradio/commit/a0800b9e4692a22f9bc6095a8d57be49fa38213c) - workflow: add oauth hint.  Thanks @hannahblair!

## 0.7.0

### Features

- [#13685](https://github.com/gradio-app/gradio/pull/13685) [`6302098`](https://github.com/gradio-app/gradio/commit/6302098bc300df0dd36f2cbea904bafca03b208d) - `gr.Workflow`: auto-create input/output nodes for model nodes (as already happens for Space nodes), replace the "Input"/"Output" buttons with a single "Component" button whose direction is derived from wiring, rename "Data" to "Dataset", let node error messages be copied, and document the `oauth_token` parameter in the View API panel.  Thanks @abidlabs!
- [#13688](https://github.com/gradio-app/gradio/pull/13688) [`321361f`](https://github.com/gradio-app/gradio/commit/321361fd8de9942e7046dcb54987d18a2a091e7e) - Workflow: resizable nodes, full-screen image view, and webcam/mic capture.  Thanks @abidlabs!

## 0.6.0

### Features

- [#13558](https://github.com/gradio-app/gradio/pull/13558) [`d07af9d`](https://github.com/gradio-app/gradio/commit/d07af9ddb77e792bea17f669905a36f2fc218c43) - workflow: add model endpoint integration.  Thanks @hannahblair!
- [#13654](https://github.com/gradio-app/gradio/pull/13654) [`2f6d04a`](https://github.com/gradio-app/gradio/commit/2f6d04acf8bd9eb147b628539a77efde168c6b92) - workflow: improve canvas authoring and examples.  Thanks @abidlabs!
- [#13668](https://github.com/gradio-app/gradio/pull/13668) [`3473879`](https://github.com/gradio-app/gradio/commit/347387984c9254be3bee97238b435bcde522b023) - workflow: add html modality.  Thanks @hannahblair!
- [#13666](https://github.com/gradio-app/gradio/pull/13666) [`d3c70fa`](https://github.com/gradio-app/gradio/commit/d3c70fa5cb3e714175953bc43a23e0773adb8259) - workflow: various UX improvements, including opening the write-access link in a browser tab automatically when a `gr.Workflow` is launched locally, and calling vision-language models through chat completions so `image-text-to-text` model nodes work.  Thanks @abidlabs!
- [#13590](https://github.com/gradio-app/gradio/pull/13590) [`d5ef897`](https://github.com/gradio-app/gradio/commit/d5ef8972dfaa1d4e051f0bb31dc16807a63398d5) - workflow: fix error banner and textarea visibility.  Thanks @hannahblair!
- [#13616](https://github.com/gradio-app/gradio/pull/13616) [`a2ddecf`](https://github.com/gradio-app/gradio/commit/a2ddecfb29a9a8489a5489ab54d9c5141a536727) - workflow: ensure we handle trailing null values.  Thanks @hannahblair!

### Fixes

- [#13612](https://github.com/gradio-app/gradio/pull/13612) [`0286f2c`](https://github.com/gradio-app/gradio/commit/0286f2c2f7cb516a486347ee009a38f1b1999747) - workflow: use anyio.to_thread to send sync server functions to thread pool.  Thanks @hannahblair!

### Dependency updates

- @gradio/client@2.4.0
- @gradio/utils@0.14.0
- @gradio/atoms@0.26.1
- @gradio/statustracker@0.15.2

## 0.5.0

### Features

- [#13544](https://github.com/gradio-app/gradio/pull/13544) [`784eb53`](https://github.com/gradio-app/gradio/commit/784eb536ab6596b0fa967419aaa93de39fa9418d) - workflow: show downstream output on subgraph run.  Thanks @hannahblair!
- [#13582](https://github.com/gradio-app/gradio/pull/13582) [`59968e8`](https://github.com/gradio-app/gradio/commit/59968e8fdc86230eebb329ce0871dfaa9fa9c746) - workflow: update input change handling.  Thanks @hannahblair!
- [#13557](https://github.com/gradio-app/gradio/pull/13557) [`55241c8`](https://github.com/gradio-app/gradio/commit/55241c890fc5f0bbfddae4ce2ec14525d594e05e) - workflow: auto add node on port click.  Thanks @hannahblair!

### Dependency updates

- @gradio/statustracker@0.15.1
- @gradio/atoms@0.26.0
- @gradio/client@2.3.1

## 0.4.0

### Features

- [#13526](https://github.com/gradio-app/gradio/pull/13526) [`53cb4ca`](https://github.com/gradio-app/gradio/commit/53cb4cae1ec3521e9170d12867253516413ba37a) - Run `pnpm lint` and `pnpm ts:check` on CI.  Thanks @abidlabs!
- [#13524](https://github.com/gradio-app/gradio/pull/13524) [`d4d340d`](https://github.com/gradio-app/gradio/commit/d4d340d1bbc1dfdec72fa46431b43f6a808f084f) - Run `gr.Workflow` subgraphs via the Gradio API — each subgraph is exposed as a named endpoint (returning all of its outputs) reusing `/info`, `/call`, and `/api`, with a "View API" panel in the canvas.  Thanks @abidlabs!

### Fixes

- [#13511](https://github.com/gradio-app/gradio/pull/13511) [`8eafb31`](https://github.com/gradio-app/gradio/commit/8eafb31ee17c134e65d1a006753b9a6ee4631f07) - refactor space and model discovery modal.  Thanks @hannahblair!

### Dependency updates

- @gradio/atoms@0.25.0
- @gradio/statustracker@0.15.0
- @gradio/utils@0.13.0
- @gradio/client@2.3.0

## 0.3.0

### Features

- [#13501](https://github.com/gradio-app/gradio/pull/13501) [`e547392`](https://github.com/gradio-app/gradio/commit/e547392d794bc8ac0bcf60f6846229e95350f2c4) - workflow: update pipeline UX around pro accounts.  Thanks @hannahblair!
- [#13517](https://github.com/gradio-app/gradio/pull/13517) [`100eaf2`](https://github.com/gradio-app/gradio/commit/100eaf2705861ccb71ea53748e2c6965a9c68bd0) - workflow: implement drag selection.  Thanks @hannahblair!
- [#13502](https://github.com/gradio-app/gradio/pull/13502) [`429faeb`](https://github.com/gradio-app/gradio/commit/429faeb643fb1afc1722c0f63fafa11603f2c87f) - Ensure every component dispatches a `change` event when its value changes.  Thanks @abidlabs!
- [#13520](https://github.com/gradio-app/gradio/pull/13520) [`9362fd9`](https://github.com/gradio-app/gradio/commit/9362fd9fdb1f5699c8902e74d33afb6c25343209) - Use local HF token in Workflow, gated behind a write-token auth model.  Thanks @abidlabs!

### Fixes

- [#13484](https://github.com/gradio-app/gradio/pull/13484) [`87f42b9`](https://github.com/gradio-app/gradio/commit/87f42b9135004f416bfc71798c55eebf8120ef9c) - workflow: preserve dropdown, radio and checkbox inputs.  Thanks @hannahblair!
- [#13489](https://github.com/gradio-app/gradio/pull/13489) [`965a36c`](https://github.com/gradio-app/gradio/commit/965a36cfa9fd4f29dcf0225b2c3da891b7e0027b) - workflow: dont render nodes for optional params on spawn.  Thanks @hannahblair!

### Dependency updates

- @gradio/client@2.2.2

## 0.2.2

### Features

- [#13497](https://github.com/gradio-app/gradio/pull/13497) [`c26e797`](https://github.com/gradio-app/gradio/commit/c26e7975ede55b4c27d22379255de0b4e69ba3c6) - fix workflow canvas repo.url.  Thanks @pngwn!

## 0.2.1

### Fixes

- [#13487](https://github.com/gradio-app/gradio/pull/13487) [`61b9715`](https://github.com/gradio-app/gradio/commit/61b9715739936a73c03408eb8b435bf7833f524f) - workflow: tweak zerogpu toggle UX.  Thanks @hannahblair!

## 0.2.0

### Features

- [#13417](https://github.com/gradio-app/gradio/pull/13417) [`127400b`](https://github.com/gradio-app/gradio/commit/127400b01538faa0cf9d8a1ea7984c5ee05e66a0) - Add `gr.Workflow` and `gr.WorkflowCanvas` for building AI pipelines visually. `gr.Workflow` accepts `graph`, `bind`, and `edges` parameters to wire Python functions into a canvas, with automatic persistence to the graph JSON file.  Thanks @hannahblair!

## 0.1.0

### Features

- Initial release: Workflow Canvas component integrated into core Gradio