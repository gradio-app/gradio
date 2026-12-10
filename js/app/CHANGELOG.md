# @self/app

## 2.5.0-dev.1

### Features

- [#14048](https://github.com/gradio-app/gradio/pull/14048) [`0326cb3`](https://github.com/gradio-app/gradio/commit/0326cb3fcf752e03402d2fd3ba1a82c01f6e1158) - Pass the client's address through the Node proxy in SSR mode.  Thanks @dawoodkhan82!
- [#14016](https://github.com/gradio-app/gradio/pull/14016) [`37d538e`](https://github.com/gradio-app/gradio/commit/37d538efb3e6089dad184009ab47c71ce80a93a3) - Make SSR mode the default when a patched Node is installed.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/theme@0.8.0-dev.0
- @gradio/client@2.8.0-dev.1
- @gradio/core@1.14.0-dev.1
- @self/build@0.7.0-dev.0

## 2.5.0-dev.0

### Features

- [#13585](https://github.com/gradio-app/gradio/pull/13585) [`8888208`](https://github.com/gradio-app/gradio/commit/88882080b380a00273e8d14e409c477cb07e9976) - Keep sessions (outputs, gr.State, running jobs) across refreshes, restarts and replicas.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/client@2.8.0-dev.0
- @gradio/core@1.14.0-dev.0

## 2.5.0

### Features

- [#14059](https://github.com/gradio-app/gradio/pull/14059) [`5819440`](https://github.com/gradio-app/gradio/commit/5819440d425ff73d66ec7124289322c7333e4edd) - add console forwarding for embedded apps.  Thanks @pngwn!

### Dependency updates

- @gradio/client@2.8.0
- @gradio/core@1.14.0

## 2.4.0

### Dependency updates

- @gradio/client@2.7.2
- @gradio/core@1.13.0

## 2.4.0

### Dependency updates

- @gradio/client@2.7.1

## 2.4.0

### Features

- [#13843](https://github.com/gradio-app/gradio/pull/13843) [`8193f16`](https://github.com/gradio-app/gradio/commit/8193f1644cf8e3746f1d10e5643240768169f5c0) - Speed up multipage app navigation.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@2.7.0
- @gradio/core@1.12.0

## 2.3.1

### Fixes

- [#13642](https://github.com/gradio-app/gradio/pull/13642) [`19cb8f7`](https://github.com/gradio-app/gradio/commit/19cb8f7bce14a7961cd4f81adb7f629c64df4988) - Align launch and event JavaScript execution.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/core@1.11.2
- @gradio/client@2.6.0

## 2.3.0

### Dependency updates

- @gradio/client@2.5.1

## 2.3.0

### Dependency updates

- @gradio/client@2.5.0

## 2.3.0

### Features

- [#13601](https://github.com/gradio-app/gradio/pull/13601) [`0ee5cc8`](https://github.com/gradio-app/gradio/commit/0ee5cc80e2915e5a1b074c892490a62f165cd80d) - Preserve browser-visible proxy origins for frontend assets and API requests, and retain app-level FastAPI root paths.  Thanks @abidlabs!
- [#13329](https://github.com/gradio-app/gradio/pull/13329) [`7ac583a`](https://github.com/gradio-app/gradio/commit/7ac583a38a4c995d172033ff6e3700390201ff21) - Make builds go zoom zoom.  Thanks @pngwn!
- [#13673](https://github.com/gradio-app/gradio/pull/13673) [`f412c6d`](https://github.com/gradio-app/gradio/commit/f412c6de20072524bf6cf45bce77a8000f9fd4b1) - Bundle postcss in standalone SSR builds.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/client@2.4.0
- @gradio/theme@0.7.0
- @gradio/core@1.10.0
- @self/build@0.6.2

## 2.2.2

### Dependency updates

- @gradio/client@2.3.1
- @gradio/core@1.9.0

## 2.2.2

### Dependency updates

- @gradio/client@2.3.0
- @gradio/theme@0.6.2
- @gradio/core@1.8.0

## 2.2.2

### Dependency updates

- @gradio/client@2.2.2

## 2.2.2

### Fixes

- [#13450](https://github.com/gradio-app/gradio/pull/13450) [`dba4a16`](https://github.com/gradio-app/gradio/commit/dba4a168ce00c15497fd2b99a3364ebbb4842b72) - preserve head script execution order.  Thanks @hysts!

## 2.2.1

### Fixes

- [#13463](https://github.com/gradio-app/gradio/pull/13463) [`58088ad`](https://github.com/gradio-app/gradio/commit/58088ad1d75eee0f93ba1c02f427ee04f60847b4) - Self-host frontend assets so that Gradio works offline!.  Thanks @abidlabs!

### Dependency updates

- @gradio/core@1.6.0

## 2.2.0

### Features

- [#13366](https://github.com/gradio-app/gradio/pull/13366) [`10f43e0`](https://github.com/gradio-app/gradio/commit/10f43e0fe187aac9594f3a9765f8addc81b63ad1) - Offload traffic to static workers and use node as the proxy.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/client@2.2.1
- @gradio/core@1.5.1

## 2.1.1

### Dependency updates

- @gradio/core@1.5.0

## 2.1.1

### Fixes

- [#13239](https://github.com/gradio-app/gradio/pull/13239) [`9efdcb5`](https://github.com/gradio-app/gradio/commit/9efdcb57b46fc808dc55051a113154489fcc237d) - Reduce `gradio` package size by restoring frontend settings.  Thanks @abidlabs!
- [#13210](https://github.com/gradio-app/gradio/pull/13210) [`4005b93`](https://github.com/gradio-app/gradio/commit/4005b93dd59d7e0d144619986f01e900659b3d0b) - Fix ZeroGPU handling for `gr.Server`.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@2.2.0
- @gradio/core@1.4.2

## 2.1.0

### Dependency updates

- @gradio/core@1.4.2

## 2.1.0

### Dependency updates

- @gradio/core@1.4.1

## 2.1.0

### Features

- [#12879](https://github.com/gradio-app/gradio/pull/12879) [`c498688`](https://github.com/gradio-app/gradio/commit/c4986883b267570d76b442899c6fc09d14e3e222) - Ensure svelte version mismatches do not break custom components.  Thanks @pngwn!

### Dependency updates

- @gradio/core@1.4.0
- @self/build@0.6.0

## 2.0.6

### Dependency updates

- @gradio/client@2.1.0

## 2.0.6

### Fixes

- [#12797](https://github.com/gradio-app/gradio/pull/12797) [`6a0c6ea`](https://github.com/gradio-app/gradio/commit/6a0c6eae53931ec137c0b8379428acc8a7ea27c9) - Refactor translation logic.  Thanks @hannahblair!

### Dependency updates

- @gradio/core@1.2.0

## 2.0.5

### Fixes

- [#12828](https://github.com/gradio-app/gradio/pull/12828) [`151cbd1`](https://github.com/gradio-app/gradio/commit/151cbd1aac0da3aeb5f0b7b33585223d2bc47138) - Fix private spaces.  Thanks @freddyaboulton!
- [#12835](https://github.com/gradio-app/gradio/pull/12835) [`5ecf6d2`](https://github.com/gradio-app/gradio/commit/5ecf6d27c50a20e2329c1aca0634924479ceb6cd) - Fix CSS root in spaces.  Thanks @freddyaboulton!
- [#12817](https://github.com/gradio-app/gradio/pull/12817) [`05acc66`](https://github.com/gradio-app/gradio/commit/05acc6627de866db6a742e0540c2733041d76a86) - Fix Login.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/client@2.0.4
- @gradio/core@1.1.3

## 2.0.4

### Fixes

- [#12800](https://github.com/gradio-app/gradio/pull/12800) [`7a1c321`](https://github.com/gradio-app/gradio/commit/7a1c321b6546ba05a353488f5133e8262c4a8a39) - Bump svelte/kit for security reasons.  Thanks @freddyaboulton!
- [#12779](https://github.com/gradio-app/gradio/pull/12779) [`ea2d3e9`](https://github.com/gradio-app/gradio/commit/ea2d3e985a8b42d188e551f517c5825c00790628) - Migrate Audio + Upload + Atoms to Svelte 5.  Thanks @dawoodkhan82!
- [#12472](https://github.com/gradio-app/gradio/pull/12472) [`9a2bc0d`](https://github.com/gradio-app/gradio/commit/9a2bc0dacdd2b3f670fae815093c61ad08eee7e3) - Re-enable SSR mode.  Thanks @pngwn!

### Dependency updates

- @gradio/client@2.0.3
- @gradio/theme@0.6.1
- @gradio/core@1.1.2
- @self/build@0.5.2

## 2.0.3

### Fixes

- [#12679](https://github.com/gradio-app/gradio/pull/12679) [`45cb6be`](https://github.com/gradio-app/gradio/commit/45cb6be9bedfbfcdad9b3ac4df26342f29143c73) - Fix SSR mode styling by enabling PostCSS custom media preprocessing.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@2.0.2
- @gradio/theme@0.6.0
- @gradio/core@1.1.1
- @self/build@0.5.1

## 2.0.2

### Dependency updates

- @gradio/client@2.0.1
- @gradio/core@1.1.0

## 2.0.2

### Fixes

- [#12508](https://github.com/gradio-app/gradio/pull/12508) [`0715279`](https://github.com/gradio-app/gradio/commit/0715279005cbd6fea3c8081996aa5afddbd27e34) - Fix custom `js` param.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/core@1.0.2

## 2.0.1

### Fixes

- [#12416](https://github.com/gradio-app/gradio/pull/12416) [`7e867fd`](https://github.com/gradio-app/gradio/commit/7e867fde9070849fb474a08544c72f2522a9cbe9) - Fix custom components for gradio 6.  Thanks @pngwn!
- [#12461](https://github.com/gradio-app/gradio/pull/12461) [`9a86e80`](https://github.com/gradio-app/gradio/commit/9a86e8064787029bc20b086c6f3191879f786e0f) - Fix Login Gradio 6.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/core@1.0.1

## 2.0.0

### Features

- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - Fix browser component tests
- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - Fix full width toast issue
- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - Rename show_api
- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - Fix Reload Mode in 6.0
- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - Reduce files in build
- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - fix custom components
- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - gr.HTML "custom components"
- [#12438](https://github.com/gradio-app/gradio/pull/12438) [`25ffc03`](https://github.com/gradio-app/gradio/commit/25ffc0398f8feb43d817c02b2ab970c16de6d797) - Svelte5 migration and bugfix

### Dependencies

- @gradio/client@2.0.0
- @gradio/core@1.0.0
- @gradio/theme@0.5.0
- @self/build@0.5.0

## 2.0.0-dev.3

### Features

- [#12383](https://github.com/gradio-app/gradio/pull/12383) [`6505763`](https://github.com/gradio-app/gradio/commit/650576399bad10f03aaa03dd9437f03b47ba378b) - Fix Reload Mode in 6.0.  Thanks @freddyaboulton!
- [#12381](https://github.com/gradio-app/gradio/pull/12381) [`36d5657`](https://github.com/gradio-app/gradio/commit/36d5657128a81739a78d6b11b3f5a632a9027ab1) - Fix full width toast issue.  Thanks @freddyaboulton!
- [#12391](https://github.com/gradio-app/gradio/pull/12391) [`5ba7e1e`](https://github.com/gradio-app/gradio/commit/5ba7e1e7d502017551c5899db175bcc9c6fb5eaa) - Reduce files in build.  Thanks @freddyaboulton!
- [#12397](https://github.com/gradio-app/gradio/pull/12397) [`f2a47fe`](https://github.com/gradio-app/gradio/commit/f2a47fe4f155a1ed93ad3e8f18504e9427ba61d2) - fix custom components.  Thanks @pngwn!

### Dependency updates

- @gradio/core@1.0.0-dev.3
- @gradio/client@2.0.0-dev.2
- @self/build@0.5.0-dev.1

## 2.0.0-dev.2

### Features

- [#12098](https://github.com/gradio-app/gradio/pull/12098) [`3965abe`](https://github.com/gradio-app/gradio/commit/3965abe584fef88e23501ffb67145fd47e517633) - gr.HTML "custom components".  Thanks @aliabid94!

### Dependency updates

- @gradio/theme@0.5.0-dev.0
- @gradio/core@1.0.0-dev.1
- @self/build@0.4.1-dev.0

## 2.0.0-dev.1

### Features

- [#12069](https://github.com/gradio-app/gradio/pull/12069) [`9de88ca`](https://github.com/gradio-app/gradio/commit/9de88ca470ce529366d259f0deaa955f658000b9) - Rename show_api.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/client@2.0.0-dev.1
- @gradio/core@1.0.0-dev.0

## 1.52.2-dev.0

### Dependency updates

- @gradio/client@2.0.0-dev.0
- @gradio/core@0.29.2

## 1.52.1

### Dependency updates

- @gradio/client@1.19.1

## 1.52.1

### Fixes

- [#11972](https://github.com/gradio-app/gradio/pull/11972) [`cc27cd7`](https://github.com/gradio-app/gradio/commit/cc27cd765559a047efffe1073063cad0e071de0c) - Fix postMessage warning when running outside hugging face spaces.  Thanks @freddyaboulton!

## 1.52.0

### Features

- [#11858](https://github.com/gradio-app/gradio/pull/11858) [`3f8ea13`](https://github.com/gradio-app/gradio/commit/3f8ea13a8ca92abf0ad34392e403a449fda3c6c2) - remove lite.  Thanks @pngwn!

### Dependency updates

- @gradio/client@1.19.0
- @gradio/core@0.29.0
- @self/build@0.4.0

## 1.51.0

### Features

- [#11833](https://github.com/gradio-app/gradio/pull/11833) [`a446fcb`](https://github.com/gradio-app/gradio/commit/a446fcba6f3fe59c32194beb7f27fb6f80b61347) - Add gr.Navbar component for multipage apps.  Thanks @abidlabs!

### Fixes

- [#11815](https://github.com/gradio-app/gradio/pull/11815) [`1a477c5`](https://github.com/gradio-app/gradio/commit/1a477c5202c13097d1089fb70a32a08db22d7660) - Fix i18n string visible during load and i18n not respecting HTML.  Thanks @freddyaboulton!
- [#11749](https://github.com/gradio-app/gradio/pull/11749) [`70f4532`](https://github.com/gradio-app/gradio/commit/70f4532a4dc7576dbdbe1d0a43a05644a0dfcf43) - fix various iFrame related UI issues when deploying to spaces.  Thanks @pngwn!

### Dependency updates

- @gradio/core@0.28.0
- @gradio/client@1.18.0
- @self/build@0.3.0

## 1.50.9

### Dependency updates

- @gradio/client@1.17.1
- @gradio/core@0.27.0

## 1.50.8

### Dependency updates

- @gradio/client@1.17.0
- @gradio/core@0.26.0

## 1.50.7

### Dependency updates

- @gradio/client@1.16.0
- @gradio/core@0.25.0

## 1.50.6

### Dependency updates

- @gradio/client@1.15.7
- @gradio/core@0.24.0

## 1.50.5

### Dependency updates

- @gradio/core@0.23.2

## 1.50.4

### Features

- [#11615](https://github.com/gradio-app/gradio/pull/11615) [`e2b66d7`](https://github.com/gradio-app/gradio/commit/e2b66d718f3a8f57b6ee224502849ee737b1b120) - fix change events for hidden components.  Thanks @pngwn!

### Dependency updates

- @gradio/core@0.23.1

## 1.50.3

### Features

- [#11543](https://github.com/gradio-app/gradio/pull/11543) [`ac95ac0`](https://github.com/gradio-app/gradio/commit/ac95ac0d8c2e65d1632376e632fb7d16131334b6) - Connection handling messaging.  Thanks @aliabid94!
- [#11584](https://github.com/gradio-app/gradio/pull/11584) [`78428cb`](https://github.com/gradio-app/gradio/commit/78428cb29bf6dc66d583b7cf93dd404aef737e75) - Fix reload mode.  Thanks @aliabid94!

### Dependency updates

- @gradio/core@0.23.0
- @gradio/client@1.15.6

## 1.50.2

### Fixes

- [#11504](https://github.com/gradio-app/gradio/pull/11504) [`1bb635d`](https://github.com/gradio-app/gradio/commit/1bb635d7721232dd715478a1c52620771dca1a20) - Fix fonts in SSR mode.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/core@0.22.0

## 1.50.1

### Features

- [#11539](https://github.com/gradio-app/gradio/pull/11539) [`6b6d95b`](https://github.com/gradio-app/gradio/commit/6b6d95b6409f9136233ba1d4f55a1cab9e040070) - Update @huggingface/space-header to 1.0.4.  Thanks @aayush4vedi!

## 1.50.0

### Features

- [#11427](https://github.com/gradio-app/gradio/pull/11427) [`6b2bcd0`](https://github.com/gradio-app/gradio/commit/6b2bcd097ae5ef999a7fb273ecf7c7e4c0eab305) - Improve load times of the Gradio front-end.  Thanks @pngwn!
- [#11511](https://github.com/gradio-app/gradio/pull/11511) [`1a99336`](https://github.com/gradio-app/gradio/commit/1a99336043076e7b0a4c4b07f97082f0361882f4) - Fix SSR.  Thanks @pngwn!

### Fixes

- [#11435](https://github.com/gradio-app/gradio/pull/11435) [`50d43a8`](https://github.com/gradio-app/gradio/commit/50d43a8e8bc2a4862668a5d46a5e6482b4f75fe3) - SSR Auth Fix.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/client@1.15.5
- @gradio/core@0.21.0

## 1.49.16

### Fixes

- [#11421](https://github.com/gradio-app/gradio/pull/11421) [`c2acf6e`](https://github.com/gradio-app/gradio/commit/c2acf6e33025fe7bbfe0660c182006651cc95090) - Preserve value in reload mode.  Thanks @aliabid94!

### Dependency updates

- @gradio/client@1.15.4
- @gradio/core@0.20.0

## 1.49.15

### Fixes

- [#11414](https://github.com/gradio-app/gradio/pull/11414) [`b2b40b6`](https://github.com/gradio-app/gradio/commit/b2b40b633d3aae5e2538198f116abd57aab6eea4) - Fixes white background appears while a Gradio app with SSR is loading.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/core@0.19.3

## 1.49.14

### Fixes

- [#11387](https://github.com/gradio-app/gradio/pull/11387) [`8245afc`](https://github.com/gradio-app/gradio/commit/8245afc669501e1e5f0d619f452455f68a3b7667) - Define root URL in frontend.  Thanks @aliabid94!

### Dependency updates

- @gradio/client@1.15.3
- @gradio/core@0.19.3

## 1.49.13

### Dependency updates

- @gradio/core@0.19.2

## 1.49.12

### Dependency updates

- @gradio/client@1.15.2
- @gradio/core@0.19.1

## 1.49.11

### Dependency updates

- @gradio/core@0.19.0

## 1.49.10

### Dependency updates

- @gradio/client@1.15.1
- @gradio/core@0.18.1

## 1.49.9

### Dependency updates

- @gradio/core@0.18.0

## 1.49.8

### Dependency updates

- @gradio/client@1.15.0
- @gradio/core@0.17.0

## 1.49.7

### Dependency updates

- @gradio/core@0.16.1

## 1.49.6

### Dependency updates

- @gradio/core@0.16.0

## 1.49.5

### Dependency updates

- @gradio/core@0.15.1

## 1.49.4

### Dependency updates

- @gradio/core@0.15.0

## 1.49.3

### Dependency updates

- @gradio/core@0.14.1

## 1.49.2

### Dependency updates

- @gradio/client@1.14.2
- @gradio/core@0.14.0

## 1.49.1

### Fixes

- [#10968](https://github.com/gradio-app/gradio/pull/10968) [`238702a`](https://github.com/gradio-app/gradio/commit/238702a709c23f9c1b6302eb143c7cb71a3a066b) - Fix Default meta social tags + Add ability to override existing meta tags.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/core@0.14.0

## 1.49.0

### Features

- [#10635](https://github.com/gradio-app/gradio/pull/10635) [`2f68c9d`](https://github.com/gradio-app/gradio/commit/2f68c9d988dcbc53a0b8e53bdb1de49c9c8c65d8) - Refactor and redesign `ImageEditor` component.  Thanks @pngwn!

### Dependency updates

- @gradio/core@0.13.2

## 1.48.1

### Dependency updates

- @gradio/wasm@0.18.1
- @gradio/client@1.14.1
- @gradio/core@0.13.2

## 1.48.0

### Features

- [#10834](https://github.com/gradio-app/gradio/pull/10834) [`c05610c`](https://github.com/gradio-app/gradio/commit/c05610c87dd7f9e9fe5d0aed2fe93e40fdd32648) - Add Deep Links.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/client@1.14.0
- @gradio/core@0.13.1
- @gradio/wasm@0.18.0

## 1.47.7

### Dependency updates

- @gradio/core@0.13.0

## 1.47.6

### Dependency updates

- @gradio/client@1.13.1
- @gradio/wasm@0.17.4
- @gradio/core@0.12.1

## 1.47.5

### Dependency updates

- @gradio/client@1.13.0
- @gradio/core@0.12.0

## 1.47.4

### Dependency updates

- @gradio/core@0.11.1

## 1.47.3

### Dependency updates

- @gradio/core@0.11.0

## 1.47.2

### Dependency updates

- @gradio/core@0.10.1

## 1.47.1

### Fixes

- [#10533](https://github.com/gradio-app/gradio/pull/10533) [`59c892d`](https://github.com/gradio-app/gradio/commit/59c892d5620951ca404bd72cae6765cf25f15bc5) - support URL params for themes in SSR mode.  Thanks @aliabid94!

### Dependency updates

- @gradio/theme@0.4.0
- @gradio/client@1.12.0
- @gradio/core@0.10.0
- @gradio/wasm@0.17.3
- @self/build@0.2.1

## 1.47.0

### Features

- [#10433](https://github.com/gradio-app/gradio/pull/10433) [`2e8dc74`](https://github.com/gradio-app/gradio/commit/2e8dc74f751be02f7217f78d241806b42fcdca04) - Allow building multipage Gradio apps.  Thanks @aliabid94!

### Dependency updates

- @gradio/client@1.11.0
- @gradio/core@0.9.0

## 1.46.3

### Dependency updates

- @gradio/wasm@0.17.2
- @gradio/core@0.8.0

## 1.46.2

### Dependency updates

- @gradio/wasm@0.17.1
- @gradio/core@0.7.0

## 1.46.1

### Dependency updates

- @gradio/wasm@0.17.0
- @gradio/core@0.7.0

## 1.46.0

### Features

- [#10270](https://github.com/gradio-app/gradio/pull/10270) [`bb11a2a`](https://github.com/gradio-app/gradio/commit/bb11a2a702ca04fde245e7d54d155cbcbde7791e) - [ZeroGPU] Handshake-based postMessage.  Thanks @cbensimon!

### Dependency updates

- @gradio/client@1.10.0
- @gradio/core@0.6.1

## 1.45.0

### Features

- [#10187](https://github.com/gradio-app/gradio/pull/10187) [`64d1864`](https://github.com/gradio-app/gradio/commit/64d1864f8fb6f2d0b274fcf7bd47bdb1f6a77980) - `manifest json` for PWA.  Thanks @whitphx!

### Dependency updates

- @gradio/client@1.9.0
- @gradio/wasm@0.16.0
- @gradio/core@0.6.0

## 1.44.2

### Dependency updates

- @gradio/core@0.5.0

## 1.44.1

### Dependency updates

- @gradio/core@0.4.1

## 1.44.0

### Features

- [#9950](https://github.com/gradio-app/gradio/pull/9950) [`fc06fe4`](https://github.com/gradio-app/gradio/commit/fc06fe41f015678a0545f4e5c99f6ae2704f0031) - Add ability to read and write from LocalStorage.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@1.8.0
- @gradio/core@0.4.0

## 1.43.1

### Dependency updates

- @gradio/wasm@0.15.0
- @gradio/core@0.3.0

## 1.43.0

### Features

- [#9794](https://github.com/gradio-app/gradio/pull/9794) [`70bda3b`](https://github.com/gradio-app/gradio/commit/70bda3bb187a7219f4707344cf47edd0a021da19) - fix storybook build.  Thanks @pngwn!

### Dependency updates

- @gradio/client@1.7.1
- @gradio/core@0.2.1

## 1.42.1

### Fixes

- [#9653](https://github.com/gradio-app/gradio/pull/9653) [`61cd768`](https://github.com/gradio-app/gradio/commit/61cd768490a12f5d63101d5434092bcd1cfc43a8) - Ensures tabs with visible set to false are not visible.  Thanks @hannahblair!

### Dependency updates

- @self/build@0.2.0
- @gradio/core@0.2.1

## 1.42.0

### Features

- [#9681](https://github.com/gradio-app/gradio/pull/9681) [`2ed2361`](https://github.com/gradio-app/gradio/commit/2ed236187a9aab18e17fc4a8079eddef7dd195a5) - Allow setting title in gr.Info/Warning/Error.  Thanks @ABucket!

### Dependency updates

- @gradio/client@1.7.0
- @gradio/wasm@0.14.2
- @self/build@0.1.1
- @gradio/core@0.2.0

## 1.41.2

### Fixes

- [#9669](https://github.com/gradio-app/gradio/pull/9669) [`70998ea`](https://github.com/gradio-app/gradio/commit/70998ea75276e677595447ac36b67e1152e589a2) - fix height in iframe.  Thanks @pngwn!

### Dependency updates

- @gradio/wasm@0.14.1
- @gradio/core@0.1.1

## 1.41.1

### Features

- [#9617](https://github.com/gradio-app/gradio/pull/9617) [`c163182`](https://github.com/gradio-app/gradio/commit/c163182d1b752ef91629f9caa13bf3cce0fb0869) - Fix dark mode detection and container height.  Thanks @pngwn!
- [#9616](https://github.com/gradio-app/gradio/pull/9616) [`ca7cd79`](https://github.com/gradio-app/gradio/commit/ca7cd79e7bdbc50570372c19391083a0f6501576) - fix devmode.  Thanks @pngwn!

### Fixes

- [#9630](https://github.com/gradio-app/gradio/pull/9630) [`2eaa066`](https://github.com/gradio-app/gradio/commit/2eaa0667e1d1a0edd1089bf8c3ffa3f563b9bca2) - Fix duplicate attribute error.  Thanks @pngwn!

### Dependency updates

- @gradio/core@0.1.1

## 1.41.0

### Features

- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - SSR e2e + fixes
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Fix custom component CLI on main/5.0
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - fix css
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Fix reload mode
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - fix SSR apps on spaces
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Fix favicon in ssr mode
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Ssr part 2
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Ensure media queries work for SSR mode

### Dependencies

- @gradio/client@1.6.0
- @gradio/core@0.1.0
- @gradio/theme@0.3.0
- @gradio/wasm@0.14.0
- @self/build@0.1.0

## 1.41.0-beta.7

### Features

- [#9590](https://github.com/gradio-app/gradio/pull/9590) [`e853c41`](https://github.com/gradio-app/gradio/commit/e853c413583d91186aef3aceb0849d0ec0494834) - SSR e2e + fixes.  Thanks @pngwn!
- [#9482](https://github.com/gradio-app/gradio/pull/9482) [`bd6c5f2`](https://github.com/gradio-app/gradio/commit/bd6c5f237b0631d86273c7684c3bf2b1011992a3) - Fix custom component CLI on main/5.0.  Thanks @freddyaboulton!
- [#9576](https://github.com/gradio-app/gradio/pull/9576) [`430a26a`](https://github.com/gradio-app/gradio/commit/430a26a4fbcbabb5e9ddb6173bf658a00960e88e) - Fix reload mode.  Thanks @freddyaboulton!
- [#9592](https://github.com/gradio-app/gradio/pull/9592) [`24fe222`](https://github.com/gradio-app/gradio/commit/24fe222fd17583d04dd31aebf60b649224e8382f) - Fix favicon in ssr mode.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/core@0.1.0-beta.6
- @self/build@0.1.0-beta.3

## 1.41.0-beta.6

### Dependency updates

- @gradio/client@1.6.0-beta.4
- @gradio/core@0.1.0-beta.5

## 1.41.0-beta.5

### Features

- [#9428](https://github.com/gradio-app/gradio/pull/9428) [`a17c7b6`](https://github.com/gradio-app/gradio/commit/a17c7b6e01bcee88b57a5231d0ff876f79adb8b1) - Ensure media queries work for SSR mode.  Thanks @pngwn!

### Dependency updates

- @gradio/core@0.1.0-beta.4

## 1.41.0-beta.4

### Dependency updates

- @gradio/wasm@0.14.0-beta.3
- @gradio/core@0.1.0-beta.4

## 1.41.0-beta.3

### Features

- [#9427](https://github.com/gradio-app/gradio/pull/9427) [`b672deb`](https://github.com/gradio-app/gradio/commit/b672deb240e1934f3cde6d257dbe93e3fa8b1857) - fix css.  Thanks @pngwn!

### Dependency updates

- @gradio/core@0.1.0-beta.3

## 1.41.0-beta.2

### Features

- [#9412](https://github.com/gradio-app/gradio/pull/9412) [`c2c2fd9`](https://github.com/gradio-app/gradio/commit/c2c2fd989348f826566773c07c0e0bda200199ff) - fix SSR apps on spaces.  Thanks @pngwn!

### Dependency updates

- @gradio/client@1.6.0-beta.3
- @gradio/core@0.1.0-beta.3

## 1.41.0-beta.1

### Features

- [#9339](https://github.com/gradio-app/gradio/pull/9339) [`4c8c6f2`](https://github.com/gradio-app/gradio/commit/4c8c6f2fe603081941c5fdc43f48a0632b9f31ad) - Ssr part 2.  Thanks @pngwn!

### Dependency updates

- @gradio/wasm@0.14.0-beta.2
- @gradio/client@1.6.0-beta.2
- @gradio/core@0.1.0-beta.2
- @self/build@0.1.0-beta.2

## 1.40.1-beta.0

### Fixes

- [#9163](https://github.com/gradio-app/gradio/pull/9163) [`2b6cbf2`](https://github.com/gradio-app/gradio/commit/2b6cbf25908e42cf027324e54ef2cc0baad11a91) - fix exports and generate types.  Thanks @pngwn!

## 1.40.0

### Features

- [#8935](https://github.com/gradio-app/gradio/pull/8935) [`f6b2b97`](https://github.com/gradio-app/gradio/commit/f6b2b97d473dd81571410cccc6e1ddfcf9fa00bc) - Initialize the client with the fake host for Lite server.  Thanks @whitphx!
- [#9102](https://github.com/gradio-app/gradio/pull/9102) [`efdc323`](https://github.com/gradio-app/gradio/commit/efdc3231a7bde38cfe45d10086d0d36a24c1b9b4) - Initial SSR refactor.  Thanks @pngwn!
- [#9110](https://github.com/gradio-app/gradio/pull/9110) [`e1e7ad3`](https://github.com/gradio-app/gradio/commit/e1e7ad3add2679cafab5c05856aba6e28c0f2b76) - fix version + pkg name.  Thanks @pngwn!

## 1.39.2

### Dependency updates

- @gradio/code@0.8.2
- @gradio/paramviewer@0.4.20
- @gradio/atoms@0.7.9
- @gradio/statustracker@0.7.4
- @gradio/column@0.1.2
- @gradio/client@1.5.0
- @gradio/gallery@0.12.0
- @gradio/icons@0.7.0
- @gradio/upload@0.12.2
- @gradio/markdown@0.9.2
- @gradio/plot@0.6.3
- @gradio/image@0.14.0
- @gradio/file@0.9.2
- @gradio/chatbot@0.12.4
- @gradio/annotatedimage@0.7.0
- @gradio/imageeditor@0.9.0
- @gradio/nativeplot@0.3.0
- @gradio/model3d@0.12.0
- @gradio/audio@0.13.2
- @gradio/button@0.2.49
- @gradio/dataframe@0.9.2
- @gradio/dataset@0.2.3
- @gradio/downloadbutton@0.1.26
- @gradio/fileexplorer@0.4.17
- @gradio/multimodaltextbox@0.5.5
- @gradio/simpleimage@0.6.5
- @gradio/uploadbutton@0.6.17
- @gradio/video@0.10.2
- @gradio/datetime@0.1.2
- @gradio/dropdown@0.7.11
- @gradio/form@0.1.23
- @gradio/highlightedtext@0.7.5
- @gradio/html@0.3.4
- @gradio/json@0.3.1
- @gradio/label@0.3.11
- @gradio/simpledropdown@0.2.11
- @gradio/simpletextbox@0.2.11
- @gradio/textbox@0.6.10
- @gradio/accordion@0.3.21
- @gradio/box@0.1.23
- @gradio/checkbox@0.3.11
- @gradio/checkboxgroup@0.5.11
- @gradio/colorpicker@0.3.11
- @gradio/fallback@0.3.11
- @gradio/number@0.4.11
- @gradio/radio@0.5.11
- @gradio/slider@0.4.11
- @gradio/row@0.1.3

## 1.39.1

### Dependency updates

- @gradio/atoms@0.7.8
- @gradio/icons@0.6.1
- @gradio/utils@0.5.2
- @gradio/statustracker@0.7.3
- @gradio/upload@0.12.1
- @gradio/image@0.13.1
- @gradio/video@0.10.1
- @gradio/code@0.8.1
- @gradio/paramviewer@0.4.19
- @gradio/json@0.3.0
- @gradio/multimodaltextbox@0.5.4
- @gradio/nativeplot@0.2.0
- @gradio/annotatedimage@0.6.15
- @gradio/audio@0.13.1
- @gradio/chatbot@0.12.3
- @gradio/datetime@0.1.1
- @gradio/dropdown@0.7.10
- @gradio/file@0.9.1
- @gradio/fileexplorer@0.4.16
- @gradio/form@0.1.22
- @gradio/gallery@0.11.4
- @gradio/highlightedtext@0.7.4
- @gradio/imageeditor@0.8.1
- @gradio/label@0.3.10
- @gradio/markdown@0.9.1
- @gradio/model3d@0.11.2
- @gradio/plot@0.6.2
- @gradio/simpledropdown@0.2.10
- @gradio/simpleimage@0.6.4
- @gradio/simpletextbox@0.2.10
- @gradio/textbox@0.6.9
- @gradio/button@0.2.48
- @gradio/dataframe@0.9.1
- @gradio/dataset@0.2.2
- @gradio/uploadbutton@0.6.16
- @gradio/accordion@0.3.20
- @gradio/checkbox@0.3.10
- @gradio/checkboxgroup@0.5.10
- @gradio/colorpicker@0.3.10
- @gradio/column@0.1.2
- @gradio/downloadbutton@0.1.25
- @gradio/fallback@0.3.10
- @gradio/html@0.3.3
- @gradio/number@0.4.10
- @gradio/radio@0.5.10
- @gradio/row@0.1.3
- @gradio/slider@0.4.10
- @gradio/tabitem@0.2.13
- @gradio/tabs@0.2.12
- @gradio/timer@0.3.1
- @gradio/group@0.1.1
- @gradio/box@0.1.22

## 1.39.0

### Features

- [#8832](https://github.com/gradio-app/gradio/pull/8832) [`e75f2ca`](https://github.com/gradio-app/gradio/commit/e75f2ca2da4f41f25459b98bedaa940c887e6a93) - Fix build for pre-release.  Thanks @pngwn!
- [#8846](https://github.com/gradio-app/gradio/pull/8846) [`76c1759`](https://github.com/gradio-app/gradio/commit/76c175935019833baef709a5cf401d2263ca72ee) - add space header.  Thanks @pngwn!
- [#8804](https://github.com/gradio-app/gradio/pull/8804) [`1d09925`](https://github.com/gradio-app/gradio/commit/1d09925469a5f96e8d3a972a28841903fa1c7265) - Fix Lite's <Playground />.  Thanks @whitphx!
- [#8807](https://github.com/gradio-app/gradio/pull/8807) [`a238af4`](https://github.com/gradio-app/gradio/commit/a238af4d688c4e030e37c2ef01d5c80d6d940912) - Refactor plots to drop `altair` and use `vega.js` directly.  Thanks @aliabid94!

### Fixes

- [#8818](https://github.com/gradio-app/gradio/pull/8818) [`2de9a97`](https://github.com/gradio-app/gradio/commit/2de9a97ae953cc5c58c0d33d8966e638e76f950f) - Refactoring <gradio-lite /> component making the code simpler and fixing a Playground mode bug.  Thanks @whitphx!

### Dependency updates

- @gradio/code@0.8.0
- @gradio/paramviewer@0.4.18
- @gradio/audio@0.13.0
- @gradio/video@0.10.0
- @gradio/wasm@0.12.0
- @gradio/markdown@0.9.0
- @gradio/chatbot@0.12.2
- @gradio/client@1.4.0
- @gradio/image@0.13.0
- @gradio/dataframe@0.9.0
- @gradio/statustracker@0.7.2
- @gradio/imageeditor@0.8.0
- @gradio/file@0.9.0
- @gradio/upload@0.12.0
- @gradio/datetime@0.1.0
- @gradio/nativeplot@0.1.0
- @gradio/atoms@0.7.7
- @gradio/simpleimage@0.6.3
- @gradio/annotatedimage@0.6.14
- @gradio/model3d@0.11.1
- @gradio/button@0.2.47
- @gradio/dataset@0.2.1
- @gradio/downloadbutton@0.1.24
- @gradio/fileexplorer@0.4.15
- @gradio/gallery@0.11.3
- @gradio/multimodaltextbox@0.5.3
- @gradio/uploadbutton@0.6.15
- @gradio/accordion@0.3.19
- @gradio/checkbox@0.3.9
- @gradio/checkboxgroup@0.5.9
- @gradio/colorpicker@0.3.9
- @gradio/column@0.1.2
- @gradio/dropdown@0.7.9
- @gradio/fallback@0.3.9
- @gradio/highlightedtext@0.7.3
- @gradio/html@0.3.2
- @gradio/json@0.2.9
- @gradio/label@0.3.9
- @gradio/number@0.4.9
- @gradio/plot@0.6.1
- @gradio/radio@0.5.9
- @gradio/row@0.1.3
- @gradio/simpledropdown@0.2.9
- @gradio/simpletextbox@0.2.9
- @gradio/slider@0.4.9
- @gradio/textbox@0.6.8
- @gradio/box@0.1.21
- @gradio/form@0.1.21

## 1.38.1

### Dependency updates

- @gradio/chatbot@0.12.1

## 1.38.0

### Features

- [#8713](https://github.com/gradio-app/gradio/pull/8713) [`e3c7079`](https://github.com/gradio-app/gradio/commit/e3c7079e380880d5759d98d180eaf688122f1c69) - Time range component.  Thanks @aliabid94!

### Fixes

- [#8505](https://github.com/gradio-app/gradio/pull/8505) [`2943d6d`](https://github.com/gradio-app/gradio/commit/2943d6d68847314885dc6c5c0247083116017ca0) - Add Timer component.  Thanks @aliabid94!
- [#8720](https://github.com/gradio-app/gradio/pull/8720) [`936c713`](https://github.com/gradio-app/gradio/commit/936c7137a99ef59efdf75bae5dd27eea2ac1f577) - Documents auth in the guides, in the view API page, and also types the Blocks.config object.  Thanks @abidlabs!

### Dependency updates

- @gradio/atoms@0.7.6
- @gradio/utils@0.5.1
- @gradio/statustracker@0.7.1
- @gradio/client@1.3.0
- @gradio/markdown@0.8.1
- @gradio/upload@0.11.5
- @gradio/button@0.2.46
- @gradio/paramviewer@0.4.17
- @gradio/dataframe@0.8.13
- @gradio/timer@0.3.0
- @gradio/code@0.7.0
- @gradio/chatbot@0.12.0
- @gradio/image@0.12.2
- @gradio/icons@0.6.0
- @gradio/plot@0.6.0
- @gradio/dataset@0.2.0
- @gradio/model3d@0.11.0
- @gradio/annotatedimage@0.6.13
- @gradio/audio@0.12.2
- @gradio/downloadbutton@0.1.23
- @gradio/file@0.8.5
- @gradio/fileexplorer@0.4.14
- @gradio/gallery@0.11.2
- @gradio/imageeditor@0.7.13
- @gradio/multimodaltextbox@0.5.2
- @gradio/simpleimage@0.6.2
- @gradio/uploadbutton@0.6.14
- @gradio/video@0.9.2
- @gradio/accordion@0.3.18
- @gradio/checkbox@0.3.8
- @gradio/checkboxgroup@0.5.8
- @gradio/colorpicker@0.3.8
- @gradio/column@0.1.2
- @gradio/datetime@0.0.2
- @gradio/dropdown@0.7.8
- @gradio/fallback@0.3.8
- @gradio/form@0.1.20
- @gradio/highlightedtext@0.7.2
- @gradio/html@0.3.1
- @gradio/json@0.2.8
- @gradio/label@0.3.8
- @gradio/number@0.4.8
- @gradio/radio@0.5.8
- @gradio/row@0.1.3
- @gradio/simpledropdown@0.2.8
- @gradio/simpletextbox@0.2.8
- @gradio/slider@0.4.8
- @gradio/tabitem@0.2.12
- @gradio/tabs@0.2.11
- @gradio/textbox@0.6.7
- @gradio/group@0.1.1
- @gradio/box@0.1.20

## 1.37.1

### Dependency updates

- @gradio/code@0.6.13
- @gradio/upload@0.11.4
- @gradio/client@1.2.1
- @gradio/gallery@0.11.1
- @gradio/image@0.12.1
- @gradio/chatbot@0.11.1
- @gradio/file@0.8.4
- @gradio/multimodaltextbox@0.5.1
- @gradio/fileexplorer@0.4.13
- @gradio/annotatedimage@0.6.12
- @gradio/audio@0.12.1
- @gradio/button@0.2.45
- @gradio/dataframe@0.8.12
- @gradio/dataset@0.1.45
- @gradio/imageeditor@0.7.12
- @gradio/model3d@0.10.12
- @gradio/simpleimage@0.6.1
- @gradio/uploadbutton@0.6.13
- @gradio/video@0.9.1
- @gradio/downloadbutton@0.1.22

## 1.37.0

### Features

- [#8131](https://github.com/gradio-app/gradio/pull/8131) [`bb504b4`](https://github.com/gradio-app/gradio/commit/bb504b494947a287d6386e0e7ead3860c0f15223) - Gradio components in `gr.Chatbot()`.  Thanks @dawoodkhan82!
- [#8489](https://github.com/gradio-app/gradio/pull/8489) [`c2a0d05`](https://github.com/gradio-app/gradio/commit/c2a0d056d679d90631d9ccd944dadd67e7e03b7f) - Control Display of Error, Info, Warning.  Thanks @freddyaboulton!
- [#8571](https://github.com/gradio-app/gradio/pull/8571) [`a77877f`](https://github.com/gradio-app/gradio/commit/a77877f62df7c610fcfac7b3b00e186a087c8ec6) - First time loading performance optimization.  Thanks @baojianting!

### Fixes

- [#8599](https://github.com/gradio-app/gradio/pull/8599) [`ca125b7`](https://github.com/gradio-app/gradio/commit/ca125b728a0803a5b5ed71a5189e6b68175edcad) - Fix reload mode for jupyter notebook and stateful demos.  Thanks @freddyaboulton!
- [#8521](https://github.com/gradio-app/gradio/pull/8521) [`900cf25`](https://github.com/gradio-app/gradio/commit/900cf25256a5b0563860097d69aac28b6afbfd8b) - Ensure frontend functions work when they don't return a value.  Thanks @pngwn!

### Dependency updates

- @gradio/code@0.6.12
- @gradio/atoms@0.7.5
- @gradio/audio@0.12.0
- @gradio/chatbot@0.11.0
- @gradio/gallery@0.11.0
- @gradio/image@0.12.0
- @gradio/multimodaltextbox@0.5.0
- @gradio/plot@0.5.0
- @gradio/simpleimage@0.6.0
- @gradio/utils@0.5.0
- @gradio/video@0.9.0
- @gradio/icons@0.5.0
- @gradio/wasm@0.11.0
- @gradio/client@1.2.0
- @gradio/statustracker@0.7.0
- @gradio/html@0.3.0
- @gradio/dataset@0.1.44
- @gradio/markdown@0.8.0
- @gradio/imageeditor@0.7.11
- @gradio/accordion@0.3.17
- @gradio/annotatedimage@0.6.11
- @gradio/button@0.2.44
- @gradio/checkbox@0.3.7
- @gradio/checkboxgroup@0.5.7
- @gradio/colorpicker@0.3.7
- @gradio/column@0.1.2
- @gradio/dataframe@0.8.11
- @gradio/downloadbutton@0.1.21
- @gradio/dropdown@0.7.7
- @gradio/fallback@0.3.7
- @gradio/file@0.8.3
- @gradio/fileexplorer@0.4.12
- @gradio/form@0.1.19
- @gradio/highlightedtext@0.7.1
- @gradio/json@0.2.7
- @gradio/label@0.3.7
- @gradio/model3d@0.10.11
- @gradio/number@0.4.7
- @gradio/paramviewer@0.4.16
- @gradio/radio@0.5.7
- @gradio/row@0.1.3
- @gradio/simpledropdown@0.2.7
- @gradio/simpletextbox@0.2.7
- @gradio/slider@0.4.7
- @gradio/tabitem@0.2.11
- @gradio/tabs@0.2.10
- @gradio/textbox@0.6.6
- @gradio/upload@0.11.3
- @gradio/uploadbutton@0.6.12
- @gradio/group@0.1.1
- @gradio/box@0.1.19

## 1.36.2

### Features

- [#8499](https://github.com/gradio-app/gradio/pull/8499) [`c5f6e77`](https://github.com/gradio-app/gradio/commit/c5f6e7722a197d4706419ade14276ddecf3196f8) - Cache break themes on change.  Thanks @aliabid94!

### Dependency updates

- @gradio/code@0.6.11
- @gradio/client@1.1.1
- @gradio/upload@0.11.2
- @gradio/annotatedimage@0.6.10
- @gradio/audio@0.11.10
- @gradio/button@0.2.43
- @gradio/chatbot@0.10.11
- @gradio/dataframe@0.8.10
- @gradio/dataset@0.1.43
- @gradio/file@0.8.2
- @gradio/fileexplorer@0.4.11
- @gradio/gallery@0.10.10
- @gradio/image@0.11.10
- @gradio/imageeditor@0.7.10
- @gradio/model3d@0.10.10
- @gradio/multimodaltextbox@0.4.11
- @gradio/simpleimage@0.5.10
- @gradio/uploadbutton@0.6.11
- @gradio/video@0.8.10
- @gradio/downloadbutton@0.1.20

## 1.36.1

### Dependency updates

- @gradio/upload@0.11.1
- @gradio/code@0.6.10
- @gradio/client@1.1.0
- @gradio/annotatedimage@0.6.9
- @gradio/audio@0.11.9
- @gradio/button@0.2.42
- @gradio/chatbot@0.10.10
- @gradio/dataframe@0.8.9
- @gradio/dataset@0.1.42
- @gradio/downloadbutton@0.1.19
- @gradio/file@0.8.1
- @gradio/fileexplorer@0.4.10
- @gradio/gallery@0.10.9
- @gradio/image@0.11.9
- @gradio/imageeditor@0.7.9
- @gradio/model3d@0.10.9
- @gradio/multimodaltextbox@0.4.10
- @gradio/simpleimage@0.5.9
- @gradio/uploadbutton@0.6.10
- @gradio/video@0.8.9

## 1.36.0

### Features

- [#8370](https://github.com/gradio-app/gradio/pull/8370) [`48eeea4`](https://github.com/gradio-app/gradio/commit/48eeea4eaab7e24168688e3c3fbafb30e4e78d51) - Refactor Cancelling Logic To Use /cancel.  Thanks @freddyaboulton!
- [#8460](https://github.com/gradio-app/gradio/pull/8460) [`8628899`](https://github.com/gradio-app/gradio/commit/86288993d9589ceb7bcc3e4d10f0adb6419d4ac5) - Support Bash in Api Recorder.  Thanks @aliabd!
- [#8444](https://github.com/gradio-app/gradio/pull/8444) [`2cd02ff`](https://github.com/gradio-app/gradio/commit/2cd02ff3b7c57cd69635d111ff25643eba30b9b0) - Remove deprecated parameters from Python Client.  Thanks @abidlabs!
- [#8473](https://github.com/gradio-app/gradio/pull/8473) [`8ca93d4`](https://github.com/gradio-app/gradio/commit/8ca93d45dd9f8948cfe87fe16ef5943139e756a7) - Improve design of api recorder.  Thanks @aliabd!
- [#8445](https://github.com/gradio-app/gradio/pull/8445) [`5c8915b`](https://github.com/gradio-app/gradio/commit/5c8915b11308756c3b7279864d240ea85f5a0b4a) - Add cURL to view API Page and add a dedicated Guide.  Thanks @abidlabs!

### Fixes

- [#8451](https://github.com/gradio-app/gradio/pull/8451) [`9d2d605`](https://github.com/gradio-app/gradio/commit/9d2d6051caed5c8749a26a6fa7480a5ae6e6c4f3) - Change client submit API to be an AsyncIterable and support more platforms.  Thanks @pngwn!
- [#8439](https://github.com/gradio-app/gradio/pull/8439) [`63d36fb`](https://github.com/gradio-app/gradio/commit/63d36fbbf4bf6dc909be9a0ffc7b6bf6621d83e8) - Handle gradio apps using `state` in the JS Client.  Thanks @hannahblair!

### Dependency updates

- @gradio/code@0.6.9
- @gradio/statustracker@0.6.0
- @gradio/client@1.0.0
- @gradio/file@0.8.0
- @gradio/upload@0.11.0
- @gradio/annotatedimage@0.6.8
- @gradio/audio@0.11.8
- @gradio/button@0.2.41
- @gradio/chatbot@0.10.9
- @gradio/dataframe@0.8.8
- @gradio/dataset@0.1.41
- @gradio/downloadbutton@0.1.18
- @gradio/fileexplorer@0.4.9
- @gradio/gallery@0.10.8
- @gradio/image@0.11.8
- @gradio/imageeditor@0.7.8
- @gradio/model3d@0.10.8
- @gradio/multimodaltextbox@0.4.9
- @gradio/simpleimage@0.5.8
- @gradio/uploadbutton@0.6.9
- @gradio/video@0.8.8
- @gradio/accordion@0.3.16
- @gradio/checkbox@0.3.6
- @gradio/checkboxgroup@0.5.6
- @gradio/colorpicker@0.3.6
- @gradio/column@0.1.2
- @gradio/dropdown@0.7.6
- @gradio/fallback@0.3.6
- @gradio/form@0.1.18
- @gradio/group@0.1.1
- @gradio/highlightedtext@0.7.0
- @gradio/html@0.2.6
- @gradio/json@0.2.6
- @gradio/label@0.3.6
- @gradio/markdown@0.7.6
- @gradio/number@0.4.6
- @gradio/paramviewer@0.4.15
- @gradio/plot@0.4.6
- @gradio/radio@0.5.6
- @gradio/row@0.1.3
- @gradio/simpledropdown@0.2.6
- @gradio/simpletextbox@0.2.6
- @gradio/slider@0.4.6
- @gradio/tabitem@0.2.10
- @gradio/tabs@0.2.9
- @gradio/textbox@0.6.5

## 1.35.9

### Dependency updates

- @gradio/chatbot@0.10.8
- @gradio/multimodaltextbox@0.4.8

## 1.35.8

### Fixes

- [#8431](https://github.com/gradio-app/gradio/pull/8431) [`9909b28`](https://github.com/gradio-app/gradio/commit/9909b28364b82b5e8bfd7d47a858a204f68b963a) - fix scrolling on spaces.  Thanks @pngwn!

## 1.35.7

### Dependency updates

- @gradio/upload@0.10.7
- @gradio/code@0.6.8
- @gradio/client@0.20.1
- @gradio/annotatedimage@0.6.7
- @gradio/audio@0.11.7
- @gradio/button@0.2.40
- @gradio/chatbot@0.10.7
- @gradio/dataframe@0.8.7
- @gradio/dataset@0.1.40
- @gradio/downloadbutton@0.1.17
- @gradio/file@0.7.7
- @gradio/fileexplorer@0.4.8
- @gradio/gallery@0.10.7
- @gradio/image@0.11.7
- @gradio/imageeditor@0.7.7
- @gradio/model3d@0.10.7
- @gradio/multimodaltextbox@0.4.7
- @gradio/simpleimage@0.5.7
- @gradio/uploadbutton@0.6.8
- @gradio/video@0.8.7

## 1.35.6

### Features

- [#8243](https://github.com/gradio-app/gradio/pull/8243) [`55f664f`](https://github.com/gradio-app/gradio/commit/55f664f2979a49acc29a73cde16c6ebdfcc91db2) - Add event listener support to render blocks.  Thanks @aliabid94!
- [#8398](https://github.com/gradio-app/gradio/pull/8398) [`945ac83`](https://github.com/gradio-app/gradio/commit/945ac837e779b120790814ea6f6f81bd2712f5f8) - Improve rendering.  Thanks @aliabid94!

### Dependency updates

- @gradio/code@0.6.7
- @gradio/client@0.20.0
- @gradio/model3d@0.10.6
- @gradio/column@0.1.2
- @gradio/row@0.1.3
- @gradio/statustracker@0.6.0
- @gradio/dataset@0.1.39
- @gradio/accordion@0.3.16
- @gradio/highlightedtext@0.7.0
- @gradio/annotatedimage@0.6.6
- @gradio/audio@0.11.6
- @gradio/button@0.2.39
- @gradio/chatbot@0.10.6
- @gradio/dataframe@0.8.6
- @gradio/downloadbutton@0.1.16
- @gradio/file@0.7.6
- @gradio/fileexplorer@0.4.7
- @gradio/gallery@0.10.6
- @gradio/image@0.11.6
- @gradio/imageeditor@0.7.6
- @gradio/multimodaltextbox@0.4.6
- @gradio/simpleimage@0.5.6
- @gradio/upload@0.10.6
- @gradio/uploadbutton@0.6.7
- @gradio/video@0.8.6
- @gradio/tabitem@0.2.10
- @gradio/checkbox@0.3.6
- @gradio/checkboxgroup@0.5.6
- @gradio/colorpicker@0.3.6
- @gradio/dropdown@0.7.6
- @gradio/fallback@0.3.6
- @gradio/html@0.2.6
- @gradio/json@0.2.6
- @gradio/label@0.3.6
- @gradio/markdown@0.7.6
- @gradio/number@0.4.6
- @gradio/paramviewer@0.4.15
- @gradio/plot@0.4.6
- @gradio/radio@0.5.6
- @gradio/simpledropdown@0.2.6
- @gradio/simpletextbox@0.2.6
- @gradio/slider@0.4.6
- @gradio/textbox@0.6.5

## 1.35.5

### Dependency updates

- @gradio/utils@0.4.2
- @gradio/atoms@0.7.4
- @gradio/statustracker@0.5.5
- @gradio/upload@0.10.5
- @gradio/tabs@0.2.9
- @gradio/code@0.6.6
- @gradio/markdown@0.7.5
- @gradio/theme@0.2.3
- @gradio/client@0.19.4
- @gradio/audio@0.11.5
- @gradio/image@0.11.5
- @gradio/video@0.8.5
- @gradio/chatbot@0.10.5
- @gradio/file@0.7.5
- @gradio/dataframe@0.8.5
- @gradio/highlightedtext@0.6.4
- @gradio/plot@0.4.5
- @gradio/fileexplorer@0.4.6
- @gradio/gallery@0.10.5
- @gradio/annotatedimage@0.6.5
- @gradio/button@0.2.38
- @gradio/dataset@0.1.38
- @gradio/downloadbutton@0.1.15
- @gradio/imageeditor@0.7.5
- @gradio/model3d@0.10.5
- @gradio/multimodaltextbox@0.4.5
- @gradio/simpleimage@0.5.5
- @gradio/uploadbutton@0.6.6
- @gradio/accordion@0.3.15
- @gradio/checkbox@0.3.5
- @gradio/checkboxgroup@0.5.5
- @gradio/colorpicker@0.3.5
- @gradio/dropdown@0.7.5
- @gradio/fallback@0.3.5
- @gradio/form@0.1.18
- @gradio/html@0.2.5
- @gradio/json@0.2.5
- @gradio/label@0.3.5
- @gradio/number@0.4.5
- @gradio/paramviewer@0.4.14
- @gradio/radio@0.5.5
- @gradio/simpledropdown@0.2.5
- @gradio/simpletextbox@0.2.5
- @gradio/slider@0.4.5
- @gradio/tabitem@0.2.9
- @gradio/textbox@0.6.4
- @gradio/box@0.1.18

## 1.35.4

### Fixes

- [#8247](https://github.com/gradio-app/gradio/pull/8247) [`8f46556`](https://github.com/gradio-app/gradio/commit/8f46556b38e35cffbadac74ff80445dceea3bcf5) - Fix api recorder.  Thanks @abidlabs!

## 1.35.3

### Features

- [#8279](https://github.com/gradio-app/gradio/pull/8279) [`4350215`](https://github.com/gradio-app/gradio/commit/4350215348981aba6dea473884b047f096dcdf0f) - Link to troubleshooting guide in the custom component loading status.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/code@0.6.5
- @gradio/client@0.19.3
- @gradio/statustracker@0.5.4
- @gradio/annotatedimage@0.6.4
- @gradio/audio@0.11.4
- @gradio/button@0.2.37
- @gradio/chatbot@0.10.4
- @gradio/dataframe@0.8.4
- @gradio/dataset@0.1.37
- @gradio/downloadbutton@0.1.14
- @gradio/file@0.7.4
- @gradio/fileexplorer@0.4.5
- @gradio/gallery@0.10.4
- @gradio/image@0.11.4
- @gradio/imageeditor@0.7.4
- @gradio/model3d@0.10.4
- @gradio/multimodaltextbox@0.4.4
- @gradio/simpleimage@0.5.4
- @gradio/upload@0.10.4
- @gradio/uploadbutton@0.6.5
- @gradio/video@0.8.4
- @gradio/accordion@0.3.14
- @gradio/checkbox@0.3.4
- @gradio/checkboxgroup@0.5.4
- @gradio/colorpicker@0.3.4
- @gradio/dropdown@0.7.4
- @gradio/fallback@0.3.4
- @gradio/highlightedtext@0.6.3
- @gradio/html@0.2.4
- @gradio/json@0.2.4
- @gradio/label@0.3.4
- @gradio/markdown@0.7.4
- @gradio/number@0.4.4
- @gradio/paramviewer@0.4.13
- @gradio/plot@0.4.4
- @gradio/radio@0.5.4
- @gradio/simpledropdown@0.2.4
- @gradio/simpletextbox@0.2.4
- @gradio/slider@0.4.4
- @gradio/textbox@0.6.3

## 1.35.2

### Dependency updates

- @gradio/upload@0.10.3
- @gradio/code@0.6.4
- @gradio/client@0.19.2
- @gradio/annotatedimage@0.6.3
- @gradio/audio@0.11.3
- @gradio/button@0.2.36
- @gradio/chatbot@0.10.3
- @gradio/dataframe@0.8.3
- @gradio/dataset@0.1.36
- @gradio/downloadbutton@0.1.13
- @gradio/file@0.7.3
- @gradio/fileexplorer@0.4.4
- @gradio/gallery@0.10.3
- @gradio/image@0.11.3
- @gradio/imageeditor@0.7.3
- @gradio/model3d@0.10.3
- @gradio/multimodaltextbox@0.4.3
- @gradio/simpleimage@0.5.3
- @gradio/uploadbutton@0.6.4
- @gradio/video@0.8.3

## 1.35.1

### Features

- [#8263](https://github.com/gradio-app/gradio/pull/8263) [`de52f0e`](https://github.com/gradio-app/gradio/commit/de52f0e5af75688713e4e96a195208576a4d64ad) - Reduce the analytics that are collected in Gradio.  Thanks @abidlabs!

### Fixes

- [#8272](https://github.com/gradio-app/gradio/pull/8272) [`fbf4edd`](https://github.com/gradio-app/gradio/commit/fbf4edde7c896cdf4c903463e44c31ed96111b3c) - ensure client works for private spaces.  Thanks @pngwn!

### Dependency updates

- @gradio/code@0.6.3
- @gradio/statustracker@0.5.3
- @gradio/client@0.19.1
- @gradio/accordion@0.3.13
- @gradio/annotatedimage@0.6.2
- @gradio/audio@0.11.2
- @gradio/chatbot@0.10.2
- @gradio/checkbox@0.3.3
- @gradio/checkboxgroup@0.5.3
- @gradio/colorpicker@0.3.3
- @gradio/dataframe@0.8.2
- @gradio/dropdown@0.7.3
- @gradio/fallback@0.3.3
- @gradio/file@0.7.2
- @gradio/fileexplorer@0.4.3
- @gradio/gallery@0.10.2
- @gradio/highlightedtext@0.6.2
- @gradio/html@0.2.3
- @gradio/image@0.11.2
- @gradio/imageeditor@0.7.2
- @gradio/json@0.2.3
- @gradio/label@0.3.3
- @gradio/markdown@0.7.3
- @gradio/model3d@0.10.2
- @gradio/multimodaltextbox@0.4.2
- @gradio/number@0.4.3
- @gradio/paramviewer@0.4.12
- @gradio/plot@0.4.3
- @gradio/radio@0.5.3
- @gradio/simpledropdown@0.2.3
- @gradio/simpleimage@0.5.2
- @gradio/simpletextbox@0.2.3
- @gradio/slider@0.4.3
- @gradio/textbox@0.6.2
- @gradio/video@0.8.2
- @gradio/button@0.2.35
- @gradio/dataset@0.1.35
- @gradio/downloadbutton@0.1.12
- @gradio/upload@0.10.2
- @gradio/uploadbutton@0.6.3

## 1.35.0

### Features

- [#8219](https://github.com/gradio-app/gradio/pull/8219) [`32d915a`](https://github.com/gradio-app/gradio/commit/32d915aad5c6d9b2f5fdcafef39e246fc1b2d852) - Apply clean_indent() to the file contents specified with <gradio-file> tags.  Thanks @whitphx!
- [#8110](https://github.com/gradio-app/gradio/pull/8110) [`5436031`](https://github.com/gradio-app/gradio/commit/5436031f92c1596282eb64e1e74d555f279e9697) - Render decorator 2.  Thanks @aliabid94!
- [#8197](https://github.com/gradio-app/gradio/pull/8197) [`e09b4e8`](https://github.com/gradio-app/gradio/commit/e09b4e8216b970bc1b142a0f08e7d190b954eb35) - Add support for passing keyword args to `data` in JS client.  Thanks @hannahblair!

### Fixes

- [#8252](https://github.com/gradio-app/gradio/pull/8252) [`22df61a`](https://github.com/gradio-app/gradio/commit/22df61a26adf8023f6dd49c051979990e8d3879a) - Client node fix.  Thanks @pngwn!

### Dependency updates

- @gradio/atoms@0.7.3
- @gradio/statustracker@0.5.2
- @gradio/code@0.6.2
- @gradio/markdown@0.7.2
- @gradio/client@0.19.0
- @gradio/icons@0.4.1
- @gradio/audio@0.11.1
- @gradio/image@0.11.1
- @gradio/upload@0.10.1
- @gradio/video@0.8.1
- @gradio/chatbot@0.10.1
- @gradio/multimodaltextbox@0.4.1
- @gradio/dataframe@0.8.1
- @gradio/file@0.7.1
- @gradio/gallery@0.10.1
- @gradio/imageeditor@0.7.1
- @gradio/model3d@0.10.1
- @gradio/simpleimage@0.5.1
- @gradio/annotatedimage@0.6.1
- @gradio/button@0.2.34
- @gradio/dataset@0.1.34
- @gradio/downloadbutton@0.1.11
- @gradio/fileexplorer@0.4.2
- @gradio/uploadbutton@0.6.2
- @gradio/dropdown@0.7.2
- @gradio/form@0.1.17
- @gradio/highlightedtext@0.6.1
- @gradio/json@0.2.2
- @gradio/label@0.3.2
- @gradio/plot@0.4.2
- @gradio/simpledropdown@0.2.2
- @gradio/simpletextbox@0.2.2
- @gradio/textbox@0.6.1
- @gradio/accordion@0.3.12
- @gradio/box@0.1.17
- @gradio/checkbox@0.3.2
- @gradio/checkboxgroup@0.5.2
- @gradio/colorpicker@0.3.2
- @gradio/fallback@0.3.2
- @gradio/html@0.2.2
- @gradio/number@0.4.2
- @gradio/paramviewer@0.4.11
- @gradio/radio@0.5.2
- @gradio/slider@0.4.2

## 1.34.0

### Features

- [#8121](https://github.com/gradio-app/gradio/pull/8121) [`f5b710c`](https://github.com/gradio-app/gradio/commit/f5b710c919b0ce604ea955f0d5f4faa91095ca4a) - chore(deps): update dependency eslint to v9.  Thanks @renovate!
- [#8174](https://github.com/gradio-app/gradio/pull/8174) [`a81e369`](https://github.com/gradio-app/gradio/commit/a81e36967c0973012e90ec7cf03b99cf3fea88ec) - Remove hatch installation in js/app/package.json which is no longer needed.  Thanks @whitphx!
- [#8209](https://github.com/gradio-app/gradio/pull/8209) [`b9afe93`](https://github.com/gradio-app/gradio/commit/b9afe93915401df5bd6737c89395c2477acfa585) - Rename `eventSource_Factory` and `fetch_implementation`.  Thanks @hannahblair!
- [#8109](https://github.com/gradio-app/gradio/pull/8109) [`bed2f82`](https://github.com/gradio-app/gradio/commit/bed2f82e2297b50f7b59423a3de05af0b9910724) - Implement JS Client tests.  Thanks @hannahblair!
- [#8106](https://github.com/gradio-app/gradio/pull/8106) [`d0a759f`](https://github.com/gradio-app/gradio/commit/d0a759f3df8b564e2f21421d448b24fecf287306) - Pass Error status in /dev/reload stream.  Thanks @freddyaboulton!
- [#7855](https://github.com/gradio-app/gradio/pull/7855) [`611c927`](https://github.com/gradio-app/gradio/commit/611c9273a301e925b5aad93a19272dccd53c39fa) - Lite wheel optimization.  Thanks @whitphx!

### Fixes

- [#8179](https://github.com/gradio-app/gradio/pull/8179) [`6a218b4`](https://github.com/gradio-app/gradio/commit/6a218b4148095aaa0c58d8c20973ba01c8764fc2) - rework upload to be a class method + pass client into each component.  Thanks @pngwn!
- [#8181](https://github.com/gradio-app/gradio/pull/8181) [`cf52ca6`](https://github.com/gradio-app/gradio/commit/cf52ca6a51320ece97f009a177792840b5fbc785) - Ensure connectivity to private HF spaces with SSE protocol.  Thanks @hannahblair!

### Dependency updates

- @gradio/code@0.6.1
- @gradio/atoms@0.7.2
- @gradio/client@0.18.0
- @gradio/upload@0.10.0
- @gradio/utils@0.4.1
- @gradio/wasm@0.10.1
- @gradio/statustracker@0.5.1
- @gradio/annotatedimage@0.6.0
- @gradio/audio@0.11.0
- @gradio/chatbot@0.10.0
- @gradio/dataframe@0.8.0
- @gradio/gallery@0.10.0
- @gradio/highlightedtext@0.6.0
- @gradio/image@0.11.0
- @gradio/imageeditor@0.7.0
- @gradio/multimodaltextbox@0.4.0
- @gradio/textbox@0.6.0
- @gradio/video@0.8.0
- @gradio/file@0.7.0
- @gradio/model3d@0.10.0
- @gradio/simpleimage@0.5.0
- @gradio/uploadbutton@0.6.1
- @gradio/button@0.2.33
- @gradio/dataset@0.1.33
- @gradio/downloadbutton@0.1.10
- @gradio/fileexplorer@0.4.1
- @gradio/accordion@0.3.11
- @gradio/checkbox@0.3.1
- @gradio/checkboxgroup@0.5.1
- @gradio/colorpicker@0.3.1
- @gradio/column@0.1.1
- @gradio/dropdown@0.7.1
- @gradio/fallback@0.3.1
- @gradio/form@0.1.16
- @gradio/group@0.1.1
- @gradio/html@0.2.1
- @gradio/json@0.2.1
- @gradio/label@0.3.1
- @gradio/markdown@0.7.1
- @gradio/number@0.4.1
- @gradio/paramviewer@0.4.10
- @gradio/plot@0.4.1
- @gradio/radio@0.5.1
- @gradio/row@0.1.2
- @gradio/simpledropdown@0.2.1
- @gradio/simpletextbox@0.2.1
- @gradio/slider@0.4.1
- @gradio/tabitem@0.2.8
- @gradio/tabs@0.2.8
- @gradio/box@0.1.16

## 1.33.0

### Highlights

#### Setting File Upload Limits ([#7909](https://github.com/gradio-app/gradio/pull/7909) [`2afca65`](https://github.com/gradio-app/gradio/commit/2afca6541912b37dc84f447c7ad4af21607d7c72))

We have added a `max_file_size` size parameter to `launch()` that limits to size of files uploaded to the server. This limit applies to each individual file. This parameter can be specified as a string or an integer (corresponding to the size in bytes).

The following code snippet sets a max file size of 5 megabytes.

```python
import gradio as gr

demo = gr.Interface(lambda x: x, "image", "image")

demo.launch(max_file_size="5mb")
# or
demo.launch(max_file_size=5 * gr.FileSize.MB)
```

![max_file_size_upload](https://github.com/gradio-app/gradio/assets/41651716/7547330c-a082-4901-a291-3f150a197e45)


#### Error states can now be cleared

When a component encounters an error, the error state shown in the UI can now be cleared by clicking on the `x` icon in the top right of the component. This applies to all types of errors, whether it's raised in the UI or the server.

![error_modal_calculator](https://github.com/gradio-app/gradio/assets/41651716/16cb071c-accd-45a6-9c18-0dea27d4bd98)

 Thanks @freddyaboulton!

### Features

- [#8092](https://github.com/gradio-app/gradio/pull/8092) [`659d3c5`](https://github.com/gradio-app/gradio/commit/659d3c51ae8591b8c90879f17b2b10d1d79cb331) - chore(deps): update dependency iframe-resizer to v4.3.11.  Thanks @renovate!
- [#8067](https://github.com/gradio-app/gradio/pull/8067) [`0fb058e`](https://github.com/gradio-app/gradio/commit/0fb058ec232bfaceb24f1515d16a41fa432a1ee8) - Fix the Lite custom element parser so it doesn't add the .code option when the entrypoint file is already specified.  Thanks @whitphx!
- [#8051](https://github.com/gradio-app/gradio/pull/8051) [`d665f40`](https://github.com/gradio-app/gradio/commit/d665f409704b4938d57bee6476a2d000617643c8) - Fix custom JS function caller to concat the outputs of a dep to the inputs as the arguments.  Thanks @whitphx!
- [#8056](https://github.com/gradio-app/gradio/pull/8056) [`2e469a5`](https://github.com/gradio-app/gradio/commit/2e469a5f99e52a5011a010f46e47dde7bb0c7140) - Using keys to preserve values between reloads.  Thanks @aliabid94!
- [#7646](https://github.com/gradio-app/gradio/pull/7646) [`450b8cc`](https://github.com/gradio-app/gradio/commit/450b8cc898f130f15caa3742f65c17b9f7a8f398) - Refactor JS Client.  Thanks @hannahblair!
- [#8115](https://github.com/gradio-app/gradio/pull/8115) [`595ebf7`](https://github.com/gradio-app/gradio/commit/595ebf74c5e09ad90fca0ca8a9a312f161a981aa) - Cache an error from app.submit() and show it on frontend.  Thanks @whitphx!
- [#8084](https://github.com/gradio-app/gradio/pull/8084) [`1c99570`](https://github.com/gradio-app/gradio/commit/1c99570f3cbf28f020d6e92527754dd4cae3bcdb) - Adjust `View Api` container `z-index`.  Thanks @hannahblair!

### Dependency updates

- @gradio/atoms@0.7.1
- @gradio/client@0.17.0
- @gradio/audio@0.10.0
- @gradio/label@0.3.0
- @gradio/accordion@0.3.10
- @gradio/annotatedimage@0.5.13
- @gradio/button@0.2.32
- @gradio/chatbot@0.9.0
- @gradio/checkbox@0.3.0
- @gradio/checkboxgroup@0.5.0
- @gradio/code@0.6.0
- @gradio/colorpicker@0.3.0
- @gradio/column@0.1.1
- @gradio/dataframe@0.7.0
- @gradio/dataset@0.1.32
- @gradio/downloadbutton@0.1.9
- @gradio/dropdown@0.7.0
- @gradio/fallback@0.3.0
- @gradio/file@0.6.0
- @gradio/fileexplorer@0.4.0
- @gradio/form@0.1.15
- @gradio/gallery@0.9.0
- @gradio/group@0.1.1
- @gradio/highlightedtext@0.5.0
- @gradio/html@0.2.0
- @gradio/image@0.10.0
- @gradio/imageeditor@0.6.0
- @gradio/json@0.2.0
- @gradio/markdown@0.7.0
- @gradio/model3d@0.9.0
- @gradio/multimodaltextbox@0.3.0
- @gradio/number@0.4.0
- @gradio/paramviewer@0.4.9
- @gradio/plot@0.4.0
- @gradio/radio@0.5.0
- @gradio/row@0.1.2
- @gradio/simpledropdown@0.2.0
- @gradio/simpleimage@0.4.0
- @gradio/simpletextbox@0.2.0
- @gradio/slider@0.4.0
- @gradio/statustracker@0.5.0
- @gradio/tabitem@0.2.7
- @gradio/tabs@0.2.7
- @gradio/textbox@0.5.0
- @gradio/uploadbutton@0.6.0
- @gradio/video@0.7.0
- @gradio/upload@0.9.0
- @gradio/utils@0.4.0
- @gradio/box@0.1.15

## 1.32.0

### Features

- [#8062](https://github.com/gradio-app/gradio/pull/8062) [`cecd6e4`](https://github.com/gradio-app/gradio/commit/cecd6e4c4accb3ef220284dc54a87510b3503ec9) - Update dependency iframe-resizer to v4.3.10.  Thanks @renovate!
- [#7887](https://github.com/gradio-app/gradio/pull/7887) [`5f0248e`](https://github.com/gradio-app/gradio/commit/5f0248e797af087c7fd0ad35ea7f2bd778a7cc41) - When authenticating with HF OAuth, stay in same tab.  Thanks @Wauplin!
- [#7975](https://github.com/gradio-app/gradio/pull/7975) [`c9ddd84`](https://github.com/gradio-app/gradio/commit/c9ddd847d6c57d5efc4e887180d219f2a0b5b98d) - Update the Lite custom element parser.  Thanks @whitphx!

### Fixes

- [#8028](https://github.com/gradio-app/gradio/pull/8028) [`6fafce0`](https://github.com/gradio-app/gradio/commit/6fafce06704ab8f2cd5fe6fbdb58b842e144e44d) - ensure maps are correctly shallow cloned when updating state.  Thanks @pngwn!
- [#7981](https://github.com/gradio-app/gradio/pull/7981) [`c1df2f8`](https://github.com/gradio-app/gradio/commit/c1df2f818ce285a8e7871d43b76c4959beb00956) - Fix example loading for custom components.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/utils@0.3.2
- @gradio/tabs@0.2.6
- @gradio/statustracker@0.4.12
- @gradio/code@0.5.12
- @gradio/theme@0.2.2
- @gradio/client@0.16.0
- @gradio/upload@0.8.5
- @gradio/atoms@0.7.0
- @gradio/icons@0.4.0
- @gradio/audio@0.9.12
- @gradio/image@0.9.12
- @gradio/video@0.6.12
- @gradio/markdown@0.6.10
- @gradio/chatbot@0.8.3
- @gradio/dataset@0.1.31
- @gradio/multimodaltextbox@0.2.5
- @gradio/imageeditor@0.5.0
- @gradio/highlightedtext@0.4.15
- @gradio/plot@0.3.7
- @gradio/annotatedimage@0.5.12
- @gradio/button@0.2.31
- @gradio/downloadbutton@0.1.8
- @gradio/file@0.5.12
- @gradio/fileexplorer@0.3.32
- @gradio/gallery@0.8.8
- @gradio/model3d@0.8.11
- @gradio/simpleimage@0.3.12
- @gradio/uploadbutton@0.5.8
- @gradio/dataframe@0.6.13
- @gradio/accordion@0.3.9
- @gradio/box@0.1.14
- @gradio/checkbox@0.2.15
- @gradio/checkboxgroup@0.4.9
- @gradio/colorpicker@0.2.15
- @gradio/dropdown@0.6.7
- @gradio/fallback@0.2.15
- @gradio/form@0.1.14
- @gradio/html@0.1.15
- @gradio/json@0.1.15
- @gradio/label@0.2.15
- @gradio/number@0.3.15
- @gradio/paramviewer@0.4.8
- @gradio/radio@0.4.10
- @gradio/simpledropdown@0.1.15
- @gradio/simpletextbox@0.1.15
- @gradio/slider@0.3.3
- @gradio/textbox@0.4.16
- @gradio/tabitem@0.2.6

## 1.31.0

### Features

- [#7811](https://github.com/gradio-app/gradio/pull/7811) [`b43055b`](https://github.com/gradio-app/gradio/commit/b43055b297dfe1aa56fda4cd722d878f7297a1b5) - Lite playground design changes.  Thanks @aliabd!
- [#7850](https://github.com/gradio-app/gradio/pull/7850) [`2bae1cf`](https://github.com/gradio-app/gradio/commit/2bae1cfbd41ed8ae3eea031a64899611a22a1821) - Adds an "API Recorder" to the view API page, some internal methods have been made async.  Thanks @abidlabs!

### Fixes

- [#7963](https://github.com/gradio-app/gradio/pull/7963) [`1eb4c20`](https://github.com/gradio-app/gradio/commit/1eb4c2012065c678d722477f3555ec45a9e78c14) - ensure kwargs are always in sync across the whole application.  Thanks @pngwn!
- [#7916](https://github.com/gradio-app/gradio/pull/7916) [`7c9a964`](https://github.com/gradio-app/gradio/commit/7c9a964ac6b9c2231c7439758e87b4fac56db99f) - Fix programmatic tab selection.  Thanks @aliabid94!

### Dependency updates

- @gradio/utils@0.3.1
- @gradio/atoms@0.6.2
- @gradio/statustracker@0.4.11
- @gradio/code@0.5.11
- @gradio/upload@0.8.4
- @gradio/tabs@0.2.5
- @gradio/image@0.9.11
- @gradio/markdown@0.6.9
- @gradio/theme@0.2.1
- @gradio/dropdown@0.6.6
- @gradio/imageeditor@0.4.11
- @gradio/checkboxgroup@0.4.8
- @gradio/client@0.15.1
- @gradio/chatbot@0.8.2
- @gradio/gallery@0.8.7
- @gradio/multimodaltextbox@0.2.4
- @gradio/video@0.6.11
- @gradio/dataframe@0.6.12
- @gradio/highlightedtext@0.4.14
- @gradio/plot@0.3.6
- @gradio/annotatedimage@0.5.11
- @gradio/audio@0.9.11
- @gradio/button@0.2.30
- @gradio/dataset@0.1.30
- @gradio/downloadbutton@0.1.7
- @gradio/file@0.5.11
- @gradio/fileexplorer@0.3.31
- @gradio/model3d@0.8.10
- @gradio/simpleimage@0.3.11
- @gradio/uploadbutton@0.5.7
- @gradio/accordion@0.3.8
- @gradio/checkbox@0.2.14
- @gradio/colorpicker@0.2.14
- @gradio/fallback@0.2.14
- @gradio/form@0.1.13
- @gradio/html@0.1.14
- @gradio/json@0.1.14
- @gradio/label@0.2.14
- @gradio/number@0.3.14
- @gradio/paramviewer@0.4.7
- @gradio/radio@0.4.9
- @gradio/simpledropdown@0.1.14
- @gradio/simpletextbox@0.1.14
- @gradio/slider@0.3.2
- @gradio/tabitem@0.2.5
- @gradio/textbox@0.4.15
- @gradio/box@0.1.13

## 1.30.1

### Fixes

- [#7865](https://github.com/gradio-app/gradio/pull/7865) [`7bbc3b6`](https://github.com/gradio-app/gradio/commit/7bbc3b62bf85af2d2230e5f7539efb7f1f0007a1) - JS functions break entire app if there's no input, fixed.  Thanks @aliabid94!

### Dependency updates

- @gradio/button@0.2.29
- @gradio/upload@0.8.3
- @gradio/code@0.5.10
- @gradio/client@0.15.0
- @gradio/multimodaltextbox@0.2.3
- @gradio/annotatedimage@0.5.10
- @gradio/audio@0.9.10
- @gradio/chatbot@0.8.1
- @gradio/dataset@0.1.29
- @gradio/downloadbutton@0.1.6
- @gradio/file@0.5.10
- @gradio/fileexplorer@0.3.30
- @gradio/gallery@0.8.6
- @gradio/image@0.9.10
- @gradio/imageeditor@0.4.10
- @gradio/model3d@0.8.9
- @gradio/simpleimage@0.3.10
- @gradio/uploadbutton@0.5.6
- @gradio/video@0.6.10
- @gradio/dataframe@0.6.11

## 1.30.0

### Features

- [#7852](https://github.com/gradio-app/gradio/pull/7852) [`72661e3`](https://github.com/gradio-app/gradio/commit/72661e3391a432ccd77fb3100e69fbdf95093931) - Revert the minify setting in vite.config.js which was mistakingly introduced in #6261.  Thanks @whitphx!

### Dependency updates

- @gradio/button@0.2.28
- @gradio/atoms@0.6.1
- @gradio/statustracker@0.4.10
- @gradio/code@0.5.9
- @gradio/icons@0.3.4
- @gradio/upload@0.8.2
- @gradio/audio@0.9.9
- @gradio/image@0.9.9
- @gradio/video@0.6.9
- @gradio/markdown@0.6.8
- @gradio/chatbot@0.8.0
- @gradio/downloadbutton@0.1.5
- @gradio/multimodaltextbox@0.2.2
- @gradio/annotatedimage@0.5.9
- @gradio/dropdown@0.6.5
- @gradio/file@0.5.9
- @gradio/fileexplorer@0.3.29
- @gradio/form@0.1.12
- @gradio/gallery@0.8.5
- @gradio/highlightedtext@0.4.13
- @gradio/imageeditor@0.4.9
- @gradio/json@0.1.13
- @gradio/label@0.2.13
- @gradio/model3d@0.8.8
- @gradio/plot@0.3.5
- @gradio/simpledropdown@0.1.13
- @gradio/simpleimage@0.3.9
- @gradio/simpletextbox@0.1.13
- @gradio/textbox@0.4.14
- @gradio/dataframe@0.6.10
- @gradio/dataset@0.1.28
- @gradio/uploadbutton@0.5.5
- @gradio/accordion@0.3.7
- @gradio/box@0.1.12
- @gradio/checkbox@0.2.13
- @gradio/checkboxgroup@0.4.7
- @gradio/colorpicker@0.2.13
- @gradio/fallback@0.2.13
- @gradio/html@0.1.13
- @gradio/number@0.3.13
- @gradio/paramviewer@0.4.6
- @gradio/radio@0.4.8
- @gradio/slider@0.3.1

## 1.29.0

### Features

- [#7684](https://github.com/gradio-app/gradio/pull/7684) [`755157f`](https://github.com/gradio-app/gradio/commit/755157f99c2961f2e5caeaa9b76d248b4225ea8f) - Do not reload code inside gr.NO_RELOAD context.  Thanks @freddyaboulton!
- [#7732](https://github.com/gradio-app/gradio/pull/7732) [`2efb05e`](https://github.com/gradio-app/gradio/commit/2efb05ed99a8a3575aab0a6c14a8d8b91f4e9ed7) - Adds support for kwargs and default arguments in the python client, and improves how parameter information is displayed in the "view API" page.  Thanks @abidlabs!

### Dependency updates

- @gradio/code@0.5.8
- @gradio/upload@0.8.1
- @gradio/button@0.2.27
- @gradio/statustracker@0.4.9
- @gradio/radio@0.4.7
- @gradio/wasm@0.10.0
- @gradio/atoms@0.6.0
- @gradio/slider@0.3.0
- @gradio/dataset@0.1.27
- @gradio/annotatedimage@0.5.8
- @gradio/audio@0.9.8
- @gradio/file@0.5.8
- @gradio/image@0.9.8
- @gradio/imageeditor@0.4.8
- @gradio/model3d@0.8.7
- @gradio/simpleimage@0.3.8
- @gradio/video@0.6.8
- @gradio/accordion@0.3.6
- @gradio/box@0.1.11
- @gradio/chatbot@0.7.8
- @gradio/checkbox@0.2.12
- @gradio/checkboxgroup@0.4.6
- @gradio/colorpicker@0.2.12
- @gradio/dataframe@0.6.9
- @gradio/dropdown@0.6.4
- @gradio/fallback@0.2.12
- @gradio/fileexplorer@0.3.28
- @gradio/form@0.1.11
- @gradio/gallery@0.8.4
- @gradio/highlightedtext@0.4.12
- @gradio/html@0.1.12
- @gradio/json@0.1.12
- @gradio/label@0.2.12
- @gradio/markdown@0.6.7
- @gradio/multimodaltextbox@0.2.1
- @gradio/number@0.3.12
- @gradio/paramviewer@0.4.5
- @gradio/plot@0.3.4
- @gradio/simpledropdown@0.1.12
- @gradio/simpletextbox@0.1.12
- @gradio/textbox@0.4.13
- @gradio/uploadbutton@0.5.4
- @gradio/downloadbutton@0.1.4

## 1.28.0

### Features

- [#7420](https://github.com/gradio-app/gradio/pull/7420) [`15da39f`](https://github.com/gradio-app/gradio/commit/15da39fca01d09a30cf47e7e72d7efa5052f61f8) - Multimodal Textbox (Chat Input Component).  Thanks @dawoodkhan82!
- [#7660](https://github.com/gradio-app/gradio/pull/7660) [`f739bef`](https://github.com/gradio-app/gradio/commit/f739bef6c70a2b012dd896456709eae5ee4de7d5) - Add Playground to Lite Custom Element.  Thanks @aliabd!
- [#7710](https://github.com/gradio-app/gradio/pull/7710) [`0a3870d`](https://github.com/gradio-app/gradio/commit/0a3870d52b5efc64b2d1f9a8c7314a3a8b48b90a) - Call handle_darkmode() even if `window.__gradio_mode__ === "website"` but enforce the light theme.  Thanks @whitphx!

### Fixes

- [#7564](https://github.com/gradio-app/gradio/pull/7564) [`5d1e8da`](https://github.com/gradio-app/gradio/commit/5d1e8dae5ac23f605c3b5f41dbe18751dff380a0) - batch UI updates on a per frame basis.  Thanks @pngwn!
- [#7691](https://github.com/gradio-app/gradio/pull/7691) [`84f81fe`](https://github.com/gradio-app/gradio/commit/84f81fec9287b041203a141bbf2852720f7d199c) - Fix race condition between state updates and loading_status updates.  Thanks @aliabid94!
- [#7709](https://github.com/gradio-app/gradio/pull/7709) [`f67759d`](https://github.com/gradio-app/gradio/commit/f67759dcee665cfd7c44f102f36ab23128ee2c2c) - Fix wasm_proxied_mount_css to not reuse an existing style element.  Thanks @whitphx!
- [#7703](https://github.com/gradio-app/gradio/pull/7703) [`598ad7b`](https://github.com/gradio-app/gradio/commit/598ad7baf722181a25200e9a8ba858bae39c7d82) - fix dev mode.  Thanks @pngwn!

### Dependency updates

- @gradio/code@0.5.7
- @gradio/radio@0.4.6
- @gradio/client@0.14.0
- @gradio/multimodaltextbox@0.2.0
- @gradio/upload@0.8.0
- @gradio/wasm@0.9.0
- @gradio/accordion@0.3.5
- @gradio/dataframe@0.6.8
- @gradio/dataset@0.1.26
- @gradio/markdown@0.6.6
- @gradio/annotatedimage@0.5.7
- @gradio/audio@0.9.7
- @gradio/button@0.2.26
- @gradio/chatbot@0.7.7
- @gradio/downloadbutton@0.1.3
- @gradio/file@0.5.7
- @gradio/fileexplorer@0.3.27
- @gradio/gallery@0.8.3
- @gradio/image@0.9.7
- @gradio/imageeditor@0.4.7
- @gradio/model3d@0.8.6
- @gradio/simpleimage@0.3.7
- @gradio/uploadbutton@0.5.3
- @gradio/video@0.6.7

## 1.27.0

### Features

- [#7577](https://github.com/gradio-app/gradio/pull/7577) [`7c66a29`](https://github.com/gradio-app/gradio/commit/7c66a29dea0e4e56106d95d93972225b886a9df3) - Fix the Lite custom element to initialize the app in the connected callback and dispose the app in the disconnected callback.  Thanks @whitphx!

### Fixes

- [#7643](https://github.com/gradio-app/gradio/pull/7643) [`9482c7a`](https://github.com/gradio-app/gradio/commit/9482c7a3d2d7b6abd81b786100ddc385133095a5) - fix: redundant meta tags that are unwanted.  Thanks @qkdxorjs1002!
- [#7628](https://github.com/gradio-app/gradio/pull/7628) [`ba8cc48`](https://github.com/gradio-app/gradio/commit/ba8cc48b136e701717c0c5d15ce410b4f8bf6a21) - feature detect CSSStylesheet.  Thanks @pngwn!
- [#7575](https://github.com/gradio-app/gradio/pull/7575) [`d0688b3`](https://github.com/gradio-app/gradio/commit/d0688b3c25feabb4fc7dfa0ab86086b3af7eb337) - Files should now be supplied as `file(...)` in the Client, and some fixes to `gr.load()` as well.  Thanks @abidlabs!

### Dependency updates

- @gradio/button@0.2.25
- @gradio/upload@0.7.7
- @gradio/code@0.5.6
- @gradio/client@0.13.0
- @gradio/wasm@0.8.0
- @gradio/annotatedimage@0.5.6
- @gradio/audio@0.9.6
- @gradio/chatbot@0.7.6
- @gradio/dataset@0.1.25
- @gradio/downloadbutton@0.1.2
- @gradio/file@0.5.6
- @gradio/fileexplorer@0.3.26
- @gradio/gallery@0.8.2
- @gradio/image@0.9.6
- @gradio/imageeditor@0.4.6
- @gradio/model3d@0.8.5
- @gradio/simpleimage@0.3.6
- @gradio/uploadbutton@0.5.2
- @gradio/video@0.6.6
- @gradio/dataframe@0.6.7

## 1.26.1

### Patch Changes

- Updated dependencies [[`8181695`](https://github.com/gradio-app/gradio/commit/8181695e70187e8bc2bf7518697098c8d1b9843d)]:
  - @gradio/upload@0.7.6
  - @gradio/annotatedimage@0.5.5
  - @gradio/audio@0.9.5
  - @gradio/button@0.2.24
  - @gradio/chatbot@0.7.5
  - @gradio/code@0.5.5
  - @gradio/dataframe@0.6.6
  - @gradio/dataset@0.1.24
  - @gradio/file@0.5.5
  - @gradio/fileexplorer@0.3.25
  - @gradio/gallery@0.8.1
  - @gradio/image@0.9.5
  - @gradio/imageeditor@0.4.5
  - @gradio/model3d@0.8.4
  - @gradio/simpleimage@0.3.5
  - @gradio/uploadbutton@0.5.1
  - @gradio/video@0.6.5
  - @gradio/downloadbutton@0.1.1

## 1.26.0

### Features

- [#7345](https://github.com/gradio-app/gradio/pull/7345) [`561579d`](https://github.com/gradio-app/gradio/commit/561579d9b7b860c5cb3f8131e0dced0c8114463f) - fix-tests. Thanks [@pngwn](https://github.com/pngwn)!
- [#7518](https://github.com/gradio-app/gradio/pull/7518) [`bd2c695`](https://github.com/gradio-app/gradio/commit/bd2c69532801f9a0626cd1192de158bde6068b9a) - Adds a `gr.DownloadButton` component. Thanks [@abidlabs](https://github.com/abidlabs)!

### Fixes

- [#7510](https://github.com/gradio-app/gradio/pull/7510) [`08c2d49`](https://github.com/gradio-app/gradio/commit/08c2d491ecac83268ad20f05769ef7e1335089e2) - when adding custom head html, ensure there are no duplicate meta tags. Thanks [@qkdxorjs1002](https://github.com/qkdxorjs1002)!
- [#7545](https://github.com/gradio-app/gradio/pull/7545) [`1fa2e91`](https://github.com/gradio-app/gradio/commit/1fa2e914ca4663a47743cc34acdf98c7fcc469c8) - Fixes `auth_message` so that it correctly renders HTML. Thanks [@abidlabs](https://github.com/abidlabs)!

## 1.25.2

### Fixes

- [#7505](https://github.com/gradio-app/gradio/pull/7505) [`b186767`](https://github.com/gradio-app/gradio/commit/b18676774448f44a2ef3a9490224703254cffa7c) - Fix `Gallery` preview overlay and backdrop. Thanks [@MMP0](https://github.com/MMP0)!

## 1.25.1

### Patch Changes

- Updated dependencies [[`f52cab6`](https://github.com/gradio-app/gradio/commit/f52cab634b94638d7f4625d40bf3d9afbe68040b), [`6b8a7e5`](https://github.com/gradio-app/gradio/commit/6b8a7e5d36887cdfcfbfec1536a915128df0d6b2), [`f191786`](https://github.com/gradio-app/gradio/commit/f1917867916647d383b8d7ce15e0c17f2abbdec1), [`3e4e680`](https://github.com/gradio-app/gradio/commit/3e4e680a52ba5a73c108ef1b328dacd7b6e4b566)]:
  - @gradio/fileexplorer@0.3.22
  - @gradio/dropdown@0.6.1
  - @gradio/audio@0.9.2
  - @gradio/icons@0.3.3
  - @gradio/chatbot@0.7.2
  - @gradio/annotatedimage@0.5.2
  - @gradio/atoms@0.5.3
  - @gradio/code@0.5.2
  - @gradio/file@0.5.2
  - @gradio/form@0.1.10
  - @gradio/gallery@0.7.2
  - @gradio/highlightedtext@0.4.10
  - @gradio/image@0.9.2
  - @gradio/imageeditor@0.4.2
  - @gradio/json@0.1.10
  - @gradio/label@0.2.10
  - @gradio/model3d@0.8.1
  - @gradio/plot@0.3.2
  - @gradio/simpledropdown@0.1.10
  - @gradio/simpleimage@0.3.2
  - @gradio/simpletextbox@0.1.10
  - @gradio/statustracker@0.4.7
  - @gradio/textbox@0.4.11
  - @gradio/upload@0.7.4
  - @gradio/video@0.6.2
  - @gradio/accordion@0.3.3
  - @gradio/box@0.1.10
  - @gradio/checkbox@0.2.10
  - @gradio/checkboxgroup@0.4.4
  - @gradio/colorpicker@0.2.10
  - @gradio/dataframe@0.6.3
  - @gradio/dataset@0.1.22
  - @gradio/fallback@0.2.10
  - @gradio/html@0.1.10
  - @gradio/markdown@0.6.4
  - @gradio/number@0.3.10
  - @gradio/paramviewer@0.4.3
  - @gradio/radio@0.4.4
  - @gradio/slider@0.2.10
  - @gradio/button@0.2.22
  - @gradio/uploadbutton@0.4.7

## 1.25.0

### Fixes

- [#7410](https://github.com/gradio-app/gradio/pull/7410) [`c2dfc59`](https://github.com/gradio-app/gradio/commit/c2dfc592a4988efd5a96a062eec3fb4906f71748) - remove static while pending behaviour. Thanks [@pngwn](https://github.com/pngwn)!
- [#7404](https://github.com/gradio-app/gradio/pull/7404) [`065c5b1`](https://github.com/gradio-app/gradio/commit/065c5b163c4badb9d9cbd06d627fb4ba086003e7) - Add `.key_up` event listener to `gr.Dropdown()`. Thanks [@abidlabs](https://github.com/abidlabs)!
- [#7395](https://github.com/gradio-app/gradio/pull/7395) [`46b4568`](https://github.com/gradio-app/gradio/commit/46b45683e1ea9eb40013121a8de5bee7aa98bf0b) - Allow applying `@media`, `@keyframes` and `@import` in custom CSS. Thanks [@hannahblair](https://github.com/hannahblair)!

## 1.24.0

### Features

- [#7183](https://github.com/gradio-app/gradio/pull/7183) [`49d9c48`](https://github.com/gradio-app/gradio/commit/49d9c48537aa706bf72628e3640389470138bdc6) - [WIP] Refactor file normalization to be in the backend and remove it from the frontend of each component. Thanks [@abidlabs](https://github.com/abidlabs)!
- [#6890](https://github.com/gradio-app/gradio/pull/6890) [`cccab27`](https://github.com/gradio-app/gradio/commit/cccab27fe8b6ae6860b3fff68694fa33060e18a7) - E2E tests for Lite. Thanks [@whitphx](https://github.com/whitphx)!

### Fixes

- [#7354](https://github.com/gradio-app/gradio/pull/7354) [`a7fa47a`](https://github.com/gradio-app/gradio/commit/a7fa47a175fbcf0fd6573ca19334a3a55b55bb24) - ensure Dataframes in background tabs are visible when the tab is selected. Thanks [@pngwn](https://github.com/pngwn)!
- [#7355](https://github.com/gradio-app/gradio/pull/7355) [`2244059`](https://github.com/gradio-app/gradio/commit/2244059cdbacb713530a3b760205c5464c05491c) - Ensure CSS `.dark` rule selectors are applied. Thanks [@hannahblair](https://github.com/hannahblair)!

## 1.23.0

### Features

- [#7129](https://github.com/gradio-app/gradio/pull/7129) [`ccdaec4`](https://github.com/gradio-app/gradio/commit/ccdaec45002d0a9d6016e8e2078b843a1ff9172b) - Add a `simpleimage` template for custom components. Thanks [@abidlabs](https://github.com/abidlabs)!
- [#7313](https://github.com/gradio-app/gradio/pull/7313) [`edfd05d`](https://github.com/gradio-app/gradio/commit/edfd05d18d20542d350d883d5e7f84d2774ad99e) - Expand chatinterface to full window height. Thanks [@aliabid94](https://github.com/aliabid94)!
- [#7292](https://github.com/gradio-app/gradio/pull/7292) [`aa97a5e`](https://github.com/gradio-app/gradio/commit/aa97a5e33a04ef8a0309b6ec3b2df4caaa26173e) - Improvements to API Docs. Thanks [@abidlabs](https://github.com/abidlabs)!

### Fixes

- [#7117](https://github.com/gradio-app/gradio/pull/7117) [`24157a3`](https://github.com/gradio-app/gradio/commit/24157a36028b3f606194bd9977634318650b2d46) - add background color based on the OS mode. Thanks [@aileenvl](https://github.com/aileenvl)!

## 1.22.0

### Features

- [#7084](https://github.com/gradio-app/gradio/pull/7084) [`94aa271`](https://github.com/gradio-app/gradio/commit/94aa271ab11fc3426a7e143ebaa757eb30c9911d) - Improve rapid generation performance via UI throttling. Thanks [@aliabid94](https://github.com/aliabid94)!
- [#7148](https://github.com/gradio-app/gradio/pull/7148) [`c60ad4d`](https://github.com/gradio-app/gradio/commit/c60ad4d34ab5b56a89bf6796822977e51e7a4a32) - Use Gallery as input component. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!

### Fixes

- [#7125](https://github.com/gradio-app/gradio/pull/7125) [`45f725f`](https://github.com/gradio-app/gradio/commit/45f725f8d0dc7813b3d2e768ca9582d6ad878d6f) - un-disable output components after exception is raised. Thanks [@abidlabs](https://github.com/abidlabs)!

## 1.21.0

### Highlights

#### Custom component documentation generator ([#7030](https://github.com/gradio-app/gradio/pull/7030) [`3a944ed`](https://github.com/gradio-app/gradio/commit/3a944ed9f162a224d26959a9c556346a9d205311))

If your custom component has type hints and docstrings for both parameters and return values, you can now automatically generate a documentation page and README.md with no additional effort. Simply run the following command:

```sh
gradio cc docs
```

This will generate a Gradio app that you can upload to spaces providing rich documentation for potential users. The documentation page includes:

- Installation instructions.
- A live embedded demo and working code snippet, pulled from your demo app.
- An API reference for initialising the component, with types, default values and descriptions.
- An explanation of how the component affects the user's predict function inputs and outputs.
- Any additional interfaces or classes that are necessary to understand the API reference.
- Optional links to GitHub, PyPi, and Hugging Face Spaces.

A README will also be generated detailing the same information but in a format that is optimised for viewing on GitHub or PyPi!

Thanks [@pngwn](https://github.com/pngwn)!

## 1.20.0

### Features

- [#6965](https://github.com/gradio-app/gradio/pull/6965) [`5d00dd3`](https://github.com/gradio-app/gradio/commit/5d00dd37ca14bbfef2ceac550b29dbe05ba8cab0) - Make <UploadProgress /> Wasm-compatible. Thanks [@whitphx](https://github.com/whitphx)!

### Fixes

- [#6967](https://github.com/gradio-app/gradio/pull/6967) [`5e00162`](https://github.com/gradio-app/gradio/commit/5e0016267f1d683e2daab82ee4a33d2f09513a34) - Make <Gallery /> Wasm-compatible. Thanks [@whitphx](https://github.com/whitphx)!
- [#6983](https://github.com/gradio-app/gradio/pull/6983) [`6e285be`](https://github.com/gradio-app/gradio/commit/6e285be8edeacf8730bac10b7ecd3fd5e309a950) - Fix the reloader. Thanks [@aliabid94](https://github.com/aliabid94)!

## 1.19.0

### Features

- [#6778](https://github.com/gradio-app/gradio/pull/6778) [`8a093e2`](https://github.com/gradio-app/gradio/commit/8a093e23d7993a044e5e0ff73f93a74cb75dad56) - Add a dev instruction for lite in SharedWorker mode. Thanks [@whitphx](https://github.com/whitphx)!

## 1.18.0

### Features

- [#6839](https://github.com/gradio-app/gradio/pull/6839) [`e974cf0`](https://github.com/gradio-app/gradio/commit/e974cf045c82ce8d79efdda36b9dbf6ea557baa4) - Custom JS Guide. Thanks [@dawoodkhan82](https://github.com/dawoodkhan82)!

### Fixes

- [#6863](https://github.com/gradio-app/gradio/pull/6863) [`d406855`](https://github.com/gradio-app/gradio/commit/d4068557953746662235d595ec435c42ceb24414) - Fix JS Client when app is running behind a proxy. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!
- [#6846](https://github.com/gradio-app/gradio/pull/6846) [`48d6534`](https://github.com/gradio-app/gradio/commit/48d6534b40f80e7e70a4061f97d9f2e23ba77fe1) - Add `show_api` parameter to events, and fix `gr.load()`. Also makes some minor improvements to the "view API" page when running on Spaces. Thanks [@abidlabs](https://github.com/abidlabs)!

## 1.17.0

### Features

- [#6831](https://github.com/gradio-app/gradio/pull/6831) [`f3abde8`](https://github.com/gradio-app/gradio/commit/f3abde80884d96ad69b825020c46486d9dd5cac5) - Add an option to enable header links for markdown. Thanks [@pngwn](https://github.com/pngwn)!

### Fixes

- [#6766](https://github.com/gradio-app/gradio/pull/6766) [`73268ee`](https://github.com/gradio-app/gradio/commit/73268ee2e39f23ebdd1e927cb49b8d79c4b9a144) - Improve source selection UX. Thanks [@hannahblair](https://github.com/hannahblair)!

## 1.16.2

### Patch Changes

- Updated dependencies [[`245d58e`](https://github.com/gradio-app/gradio/commit/245d58eff788e8d44a59d37a2d9b26d0f08a62b4), [`c352811`](https://github.com/gradio-app/gradio/commit/c352811f76d4126613ece0a584f8c552fdd8d1f6)]:
  - @gradio/client@0.9.2
  - @gradio/audio@0.6.2
  - @gradio/imageeditor@0.1.5
  - @gradio/annotatedimage@0.3.12
  - @gradio/button@0.2.12
  - @gradio/chatbot@0.5.4
  - @gradio/dataset@0.1.12
  - @gradio/file@0.4.2
  - @gradio/fileexplorer@0.3.12
  - @gradio/gallery@0.4.13
  - @gradio/image@0.5.2
  - @gradio/model3d@0.4.10
  - @gradio/upload@0.5.5
  - @gradio/uploadbutton@0.3.3
  - @gradio/video@0.2.2
  - @gradio/dataframe@0.4.2
  - @gradio/code@0.3.2

## 1.16.1

### Patch Changes

- Updated dependencies [[`5d51fbc`](https://github.com/gradio-app/gradio/commit/5d51fbce7826da840a2fd4940feb5d9ad6f1bc5a), [`34f9431`](https://github.com/gradio-app/gradio/commit/34f943101bf7dd6b8a8974a6131c1ed7c4a0dac0)]:
  - @gradio/model3d@0.4.9
  - @gradio/upload@0.5.4
  - @gradio/client@0.9.1
  - @gradio/annotatedimage@0.3.11
  - @gradio/audio@0.6.1
  - @gradio/button@0.2.11
  - @gradio/chatbot@0.5.3
  - @gradio/code@0.3.1
  - @gradio/dataframe@0.4.1
  - @gradio/dataset@0.1.11
  - @gradio/file@0.4.1
  - @gradio/fileexplorer@0.3.11
  - @gradio/gallery@0.4.12
  - @gradio/image@0.5.1
  - @gradio/imageeditor@0.1.4
  - @gradio/uploadbutton@0.3.2
  - @gradio/video@0.2.1

## 1.16.0

### Features

- [#6398](https://github.com/gradio-app/gradio/pull/6398) [`67ddd40`](https://github.com/gradio-app/gradio/commit/67ddd40b4b70d3a37cb1637c33620f8d197dbee0) - Lite v4. Thanks [@whitphx](https://github.com/whitphx)!
- [#6738](https://github.com/gradio-app/gradio/pull/6738) [`f3c4d78`](https://github.com/gradio-app/gradio/commit/f3c4d78b710854b94d9a15db78178e504a02c680) - reload on css changes + fix css specificity. Thanks [@pngwn](https://github.com/pngwn)!

### Fixes

- [#6639](https://github.com/gradio-app/gradio/pull/6639) [`9a6ff70`](https://github.com/gradio-app/gradio/commit/9a6ff704cd8429289c5376d3af5e4b8492df4773) - Fix issue with `head` param when adding more than one script tag. Thanks [@dawoodkhan82](https://github.com/dawoodkhan82)!

## 1.15.0

### Features

- [#6512](https://github.com/gradio-app/gradio/pull/6512) [`4f040c7`](https://github.com/gradio-app/gradio/commit/4f040c752bb3b0586a4e16eca25a1e5f596eee48) - Update zh-CN.json. Thanks [@cibimo](https://github.com/cibimo)!

## 1.14.0

### Features

- [#6537](https://github.com/gradio-app/gradio/pull/6537) [`6d3fecfa4`](https://github.com/gradio-app/gradio/commit/6d3fecfa42dde1c70a60c397434c88db77289be6) - chore(deps): update all non-major dependencies. Thanks [@renovate](https://github.com/apps/renovate)!

### Fixes

- [#6530](https://github.com/gradio-app/gradio/pull/6530) [`13ef0f0ca`](https://github.com/gradio-app/gradio/commit/13ef0f0caa13e5a1cea70d572684122419419599) - Quick fix: Make component interactive when it is in focus. Thanks [@dawoodkhan82](https://github.com/dawoodkhan82)!

## 1.13.1

### Fixes

- [#6536](https://github.com/gradio-app/gradio/pull/6536) [`1bbd6cab3`](https://github.com/gradio-app/gradio/commit/1bbd6cab3f0abe183b514b82061f0937c8480966) - Fix undefined `data` TypeError in Blocks. Thanks [@hannahblair](https://github.com/hannahblair)!

## 1.13.0

### Highlights

#### New `ImageEditor` component ([#6169](https://github.com/gradio-app/gradio/pull/6169) [`9caddc17b`](https://github.com/gradio-app/gradio/commit/9caddc17b1dea8da1af8ba724c6a5eab04ce0ed8))

A brand new component, completely separate from `Image` that provides simple editing capabilities.

- Set background images from file uploads, webcam, or just paste!
- Crop images with an improved cropping UI. App authors can event set specific crop size, or crop ratios (`1:1`, etc)
- Paint on top of any image (or no image) and erase any mistakes!
- The ImageEditor supports layers, confining draw and erase actions to that layer.
- More flexible access to data. The image component returns a composite image representing the final state of the canvas as well as providing the background and all layers as individual images.
- Fully customisable. All features can be enabled and disabled. Even the brush color swatches can be customised.

<video src="https://user-images.githubusercontent.com/12937446/284027169-31188926-fd16-4a1c-8718-998e7aae4695.mp4" autoplay muted></video>

```py

def fn(im):
    im["composite"] # the full canvas
    im["background"] # the background image
    im["layers"] # a list of individual layers


im = gr.ImageEditor(
    # decide which sources you'd like to accept
    sources=["upload", "webcam", "clipboard"],
    # set a cropsize constraint, can either be a ratio or a concrete [width, height]
    crop_size="1:1",
    # enable crop (or disable it)
    transforms=["crop"],
    # customise the brush
    brush=Brush(
      default_size="25", # or leave it as 'auto'
      color_mode="fixed", # 'fixed' hides the user swatches and colorpicker, 'defaults' shows it
      default_color="hotpink", # html names are supported
      colors=[
        "rgba(0, 150, 150, 1)", # rgb(a)
        "#fff", # hex rgb
        "hsl(360, 120, 120)" # in fact any valid colorstring
      ]
    ),
    brush=Eraser(default_size="25")
)

```

Thanks [@pngwn](https://github.com/pngwn)!

## 1.12.0

### Features

- [#6427](https://github.com/gradio-app/gradio/pull/6427) [`e0fc14659`](https://github.com/gradio-app/gradio/commit/e0fc146598ba9b081bc5fa9616d0a41c2aba2427) - Allow google analytics to work on Spaces (and other iframe situations). Thanks [@abidlabs](https://github.com/abidlabs)!

### Fixes

- [#6254](https://github.com/gradio-app/gradio/pull/6254) [`f816136a0`](https://github.com/gradio-app/gradio/commit/f816136a039fa6011be9c4fb14f573e4050a681a) - Add volume control to Audio. Thanks [@hannahblair](https://github.com/hannahblair)!
- [#6457](https://github.com/gradio-app/gradio/pull/6457) [`d00fcf89d`](https://github.com/gradio-app/gradio/commit/d00fcf89d1c3ecbc910e81bb1311479ec2b73e4e) - Gradio custom component dev mode now detects changes to Example.svelte file. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!

## 1.11.0

### Features

- [#6099](https://github.com/gradio-app/gradio/pull/6099) [`d84209703`](https://github.com/gradio-app/gradio/commit/d84209703b7a0728cdb49221e543500ddb6a8d33) - Lite: SharedWorker mode. Thanks [@whitphx](https://github.com/whitphx)!

### Fixes

- [#6383](https://github.com/gradio-app/gradio/pull/6383) [`324867f63`](https://github.com/gradio-app/gradio/commit/324867f63c920113d89a565892aa596cf8b1e486) - Fix event target. Thanks [@aliabid94](https://github.com/aliabid94)!

## 1.10.3

### Patch Changes

- Updated dependencies [[`6204ccac5`](https://github.com/gradio-app/gradio/commit/6204ccac5967763e0ebde550d04d12584243a120), [`4d3aad33a`](https://github.com/gradio-app/gradio/commit/4d3aad33a0b66639dbbb2928f305a79fb7789b2d), [`854b482f5`](https://github.com/gradio-app/gradio/commit/854b482f598e0dc47673846631643c079576da9c), [`55fda81fa`](https://github.com/gradio-app/gradio/commit/55fda81fa5918b48952729232d6e2fc55af9351d), [`37dd335e5`](https://github.com/gradio-app/gradio/commit/37dd335e5f04a8e689dd7f23ae24ad1934ea08d8), [`f1409f95e`](https://github.com/gradio-app/gradio/commit/f1409f95ed39c5565bed6a601e41f94e30196a57)]:
  - @gradio/image@0.3.4
  - @gradio/upload@0.4.0
  - @gradio/code@0.2.4
  - @gradio/textbox@0.4.2
  - @gradio/audio@0.5.0
  - @gradio/client@0.8.0
  - @gradio/gallery@0.4.5
  - @gradio/row@0.1.0
  - @gradio/video@0.1.4
  - @gradio/annotatedimage@0.3.4
  - @gradio/button@0.2.4
  - @gradio/chatbot@0.4.4
  - @gradio/dataframe@0.3.5
  - @gradio/dataset@0.1.4
  - @gradio/file@0.2.4
  - @gradio/fileexplorer@0.3.4
  - @gradio/model3d@0.4.2
  - @gradio/uploadbutton@0.1.4

## 1.10.2

### Patch Changes

- Updated dependencies [[`4b1011bab`](https://github.com/gradio-app/gradio/commit/4b1011bab03c0b6a09329e0beb9c1b17b2189878), [`bca6c2c80`](https://github.com/gradio-app/gradio/commit/bca6c2c80f7e5062427019de45c282238388af95), [`19af2806a`](https://github.com/gradio-app/gradio/commit/19af2806a58419cc551d2d1d6d8987df0db91ccb), [`d3b53a457`](https://github.com/gradio-app/gradio/commit/d3b53a4577ea05cd27e37ce7fec952028c18ed45), [`3cdeabc68`](https://github.com/gradio-app/gradio/commit/3cdeabc6843000310e1a9e1d17190ecbf3bbc780), [`fad92c29d`](https://github.com/gradio-app/gradio/commit/fad92c29dc1f5cd84341aae417c495b33e01245f)]:
  - @gradio/chatbot@0.4.3
  - @gradio/client@0.7.2
  - @gradio/audio@0.4.3
  - @gradio/dataframe@0.3.4
  - @gradio/atoms@0.2.1
  - @gradio/upload@0.3.3
  - @gradio/video@0.1.3
  - @gradio/annotatedimage@0.3.3
  - @gradio/button@0.2.3
  - @gradio/dataset@0.1.3
  - @gradio/file@0.2.3
  - @gradio/fileexplorer@0.3.3
  - @gradio/gallery@0.4.4
  - @gradio/image@0.3.3
  - @gradio/model3d@0.4.1
  - @gradio/uploadbutton@0.1.3
  - @gradio/accordion@0.2.1
  - @gradio/box@0.1.1
  - @gradio/checkbox@0.2.1
  - @gradio/checkboxgroup@0.3.2
  - @gradio/code@0.2.3
  - @gradio/colorpicker@0.2.1
  - @gradio/dropdown@0.3.1
  - @gradio/fallback@0.2.1
  - @gradio/form@0.1.1
  - @gradio/highlightedtext@0.4.1
  - @gradio/html@0.1.1
  - @gradio/json@0.1.1
  - @gradio/label@0.2.1
  - @gradio/markdown@0.3.1
  - @gradio/number@0.3.1
  - @gradio/plot@0.2.1
  - @gradio/radio@0.3.2
  - @gradio/simpledropdown@0.1.1
  - @gradio/simpletextbox@0.1.1
  - @gradio/slider@0.2.1
  - @gradio/statustracker@0.3.1
  - @gradio/textbox@0.4.1
  - @gradio/row@0.1.0

## 1.10.1

### Patch Changes

- Updated dependencies [[`92278729e`](https://github.com/gradio-app/gradio/commit/92278729ee008126af15ffe6be399236211b2f34), [`e8216be94`](https://github.com/gradio-app/gradio/commit/e8216be948f76ce064595183d11e9148badf9421)]:
  - @gradio/gallery@0.4.3
  - @gradio/dataframe@0.3.3

## 1.10.0

### Features

- [#6261](https://github.com/gradio-app/gradio/pull/6261) [`8bbeca0e7`](https://github.com/gradio-app/gradio/commit/8bbeca0e772a5a2853d02a058b35abb2c15ffaf1) - Improve Embed and CDN handling and fix a couple of related bugs. Thanks [@pngwn](https://github.com/pngwn)!

### Fixes

- [#6266](https://github.com/gradio-app/gradio/pull/6266) [`e32bac894`](https://github.com/gradio-app/gradio/commit/e32bac8944c85e0ec4831963299889d6bbfa0351) - Fix updating interactive prop. Thanks [@abidlabs](https://github.com/abidlabs)!
- [#6213](https://github.com/gradio-app/gradio/pull/6213) [`27194a987`](https://github.com/gradio-app/gradio/commit/27194a987fa7ba1234b5fc0ce8bf7fabef7033a9) - Ensure the statustracker for `gr.Image` displays in static mode. Thanks [@pngwn](https://github.com/pngwn)!
- [#6234](https://github.com/gradio-app/gradio/pull/6234) [`aaa55ce85`](https://github.com/gradio-app/gradio/commit/aaa55ce85e12f95aba9299445e9c5e59824da18e) - Video/Audio fixes. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!
- [#6236](https://github.com/gradio-app/gradio/pull/6236) [`6bce259c5`](https://github.com/gradio-app/gradio/commit/6bce259c5db7b21b327c2067e74ea20417bc89ec) - Ensure `gr.CheckboxGroup` updates as expected. Thanks [@pngwn](https://github.com/pngwn)!

## 1.9.2

### Fixes

- [#6191](https://github.com/gradio-app/gradio/pull/6191) [`b555bc09f`](https://github.com/gradio-app/gradio/commit/b555bc09ffe8e58b10da6227e2f11a0c084aa71d) - fix cdn build. Thanks [@pngwn](https://github.com/pngwn)!

## 1.9.1

### Features

- [#6137](https://github.com/gradio-app/gradio/pull/6137) [`2ba14b284`](https://github.com/gradio-app/gradio/commit/2ba14b284f908aa13859f4337167a157075a68eb) - JS Param. Thanks [@dawoodkhan82](https://github.com/dawoodkhan82)!

## 1.9.0

### Features

- [#5498](https://github.com/gradio-app/gradio/pull/5498) [`287fe6782`](https://github.com/gradio-app/gradio/commit/287fe6782825479513e79a5cf0ba0fbfe51443d7) - Improve Audio Component. Thanks [@pngwn](https://github.com/pngwn)!
- [#5498](https://github.com/gradio-app/gradio/pull/5498) [`287fe6782`](https://github.com/gradio-app/gradio/commit/287fe6782825479513e79a5cf0ba0fbfe51443d7) - Adds the ability to build the frontend and backend of custom components in preparation for publishing to pypi using `gradio_component build`. Thanks [@pngwn](https://github.com/pngwn)!
- [#5498](https://github.com/gradio-app/gradio/pull/5498) [`287fe6782`](https://github.com/gradio-app/gradio/commit/287fe6782825479513e79a5cf0ba0fbfe51443d7) - Improve Video Component. Thanks [@pngwn](https://github.com/pngwn)!
- [#5498](https://github.com/gradio-app/gradio/pull/5498) [`287fe6782`](https://github.com/gradio-app/gradio/commit/287fe6782825479513e79a5cf0ba0fbfe51443d7) - Custom components. Thanks [@pngwn](https://github.com/pngwn)!
- [#5498](https://github.com/gradio-app/gradio/pull/5498) [`287fe6782`](https://github.com/gradio-app/gradio/commit/287fe6782825479513e79a5cf0ba0fbfe51443d7) - Swap websockets for SSE. Thanks [@pngwn](https://github.com/pngwn)!

### Fixes

- [#5498](https://github.com/gradio-app/gradio/pull/5498) [`287fe6782`](https://github.com/gradio-app/gradio/commit/287fe6782825479513e79a5cf0ba0fbfe51443d7) - Pending events behavior. Thanks [@pngwn](https://github.com/pngwn)!
- [#5498](https://github.com/gradio-app/gradio/pull/5498) [`287fe6782`](https://github.com/gradio-app/gradio/commit/287fe6782825479513e79a5cf0ba0fbfe51443d7) - Reinstate types that were removed in error in #5832. Thanks [@pngwn](https://github.com/pngwn)!

## 1.9.0-beta.3

### Features

- [#6124](https://github.com/gradio-app/gradio/pull/6124) [`a7435ba9e`](https://github.com/gradio-app/gradio/commit/a7435ba9e6f8b88a838e80893eb8fedf60ccda67) - Fix static issues with Lite on v4. Thanks [@aliabd](https://github.com/aliabd)!
- [#6136](https://github.com/gradio-app/gradio/pull/6136) [`667802a6c`](https://github.com/gradio-app/gradio/commit/667802a6cdbfb2ce454a3be5a78e0990b194548a) - JS Component Documentation. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!
- [#6149](https://github.com/gradio-app/gradio/pull/6149) [`90318b1dd`](https://github.com/gradio-app/gradio/commit/90318b1dd118ae08a695a50e7c556226234ab6dc) - swap `mode` on the frontned to `interactive` to match the backend. Thanks [@pngwn](https://github.com/pngwn)!
- [#6118](https://github.com/gradio-app/gradio/pull/6118) [`88bccfdba`](https://github.com/gradio-app/gradio/commit/88bccfdba3df2df4b2747ea5d649ed528047cf50) - Improve Video Component. Thanks [@hannahblair](https://github.com/hannahblair)!
- [#6126](https://github.com/gradio-app/gradio/pull/6126) [`865a22d5c`](https://github.com/gradio-app/gradio/commit/865a22d5c60fd97aeca968e55580b403743a23ec) - Refactor `Blocks.load()` so that it is in the same style as the other listeners. Thanks [@abidlabs](https://github.com/abidlabs)!
- [#6157](https://github.com/gradio-app/gradio/pull/6157) [`db143bdd1`](https://github.com/gradio-app/gradio/commit/db143bdd13b830f3bfd513bbfbc0cd1403522b84) - Make output components not editable if they are being updated. Thanks [@dawoodkhan82](https://github.com/dawoodkhan82)!
- [#6069](https://github.com/gradio-app/gradio/pull/6069) [`bf127e124`](https://github.com/gradio-app/gradio/commit/bf127e1241a41401e144874ea468dff8474eb505) - Swap websockets for SSE. Thanks [@aliabid94](https://github.com/aliabid94)!

## 1.9.0-beta.2

### Features

- [#6016](https://github.com/gradio-app/gradio/pull/6016) [`83e947676`](https://github.com/gradio-app/gradio/commit/83e947676d327ca2ab6ae2a2d710c78961c771a0) - Format js in v4 branch. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!
- [#5966](https://github.com/gradio-app/gradio/pull/5966) [`9cad2127b`](https://github.com/gradio-app/gradio/commit/9cad2127b965023687470b3abfe620e188a9da6e) - Improve Audio Component. Thanks [@hannahblair](https://github.com/hannahblair)!
- [#5955](https://github.com/gradio-app/gradio/pull/5955) [`825c9cddc`](https://github.com/gradio-app/gradio/commit/825c9cddc83a09457d8c85ebeecb4bc705572d82) - Fix dev mode model3D. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!
- [#6107](https://github.com/gradio-app/gradio/pull/6107) [`9a40de7bf`](https://github.com/gradio-app/gradio/commit/9a40de7bff5844c8a135e73c7d175eb02b63a966) - Fix: Move to cache in init postprocess + Fallback Fixes. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!
- [#6089](https://github.com/gradio-app/gradio/pull/6089) [`cd8146ba0`](https://github.com/gradio-app/gradio/commit/cd8146ba053fbcb56cf5052e658e4570d457fb8a) - Update logos for v4. Thanks [@abidlabs](https://github.com/abidlabs)!
- [#5996](https://github.com/gradio-app/gradio/pull/5996) [`9cf40f76f`](https://github.com/gradio-app/gradio/commit/9cf40f76fed1c0f84b5a5336a9b0100f8a9b4ee3) - V4: Simple dropdown. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!
- [#5990](https://github.com/gradio-app/gradio/pull/5990) [`85056de5c`](https://github.com/gradio-app/gradio/commit/85056de5cd4e90a10cbfcefab74037dbc622b26b) - V4: Simple textbox. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!

### Fixes

- [#6065](https://github.com/gradio-app/gradio/pull/6065) [`7d07001e8`](https://github.com/gradio-app/gradio/commit/7d07001e8e7ca9cbd2251632667b3a043de49f49) - fix storybook. Thanks [@pngwn](https://github.com/pngwn)!
- [#5826](https://github.com/gradio-app/gradio/pull/5826) [`ce036c5d4`](https://github.com/gradio-app/gradio/commit/ce036c5d47e741e29812654bcc641ea6be876504) - Pending events behavior. Thanks [@dawoodkhan82](https://github.com/dawoodkhan82)!
- [#6046](https://github.com/gradio-app/gradio/pull/6046) [`dbb7de5e0`](https://github.com/gradio-app/gradio/commit/dbb7de5e02c53fee05889d696d764d212cb96c74) - fix tests. Thanks [@pngwn](https://github.com/pngwn)!
- [#6076](https://github.com/gradio-app/gradio/pull/6076) [`f3f98f923`](https://github.com/gradio-app/gradio/commit/f3f98f923c9db506284b8440e18a3ac7ddd8398b) - Lite error handler. Thanks [@whitphx](https://github.com/whitphx)!

## 1.9.0-beta.1

### Patch Changes

- Updated dependencies [[`174b73619`](https://github.com/gradio-app/gradio/commit/174b736194756e23f51bbaf6f850bac5f1ca95b5), [`5fbda0bd2`](https://github.com/gradio-app/gradio/commit/5fbda0bd2b2bbb2282249b8875d54acf87cd7e84)]:
  - @gradio/wasm@0.2.0-beta.1
  - @gradio/audio@0.4.0-beta.7
  - @gradio/image@0.3.0-beta.7
  - @gradio/video@0.1.0-beta.7
  - @gradio/gallery@0.4.0-beta.7
  - @gradio/row@0.1.0-beta.1

## 1.9.0-beta.0

### Features

- [#5960](https://github.com/gradio-app/gradio/pull/5960) [`319c30f3f`](https://github.com/gradio-app/gradio/commit/319c30f3fccf23bfe1da6c9b132a6a99d59652f7) - rererefactor frontend files. Thanks [@pngwn](https://github.com/pngwn)!
- [#5956](https://github.com/gradio-app/gradio/pull/5956) [`f769876e0`](https://github.com/gradio-app/gradio/commit/f769876e0fa62336425c4e8ada5e09f38353ff01) - Apply formatter (and small refactoring) to the Lite-related frontend code. Thanks [@whitphx](https://github.com/whitphx)!
- [#5498](https://github.com/gradio-app/gradio/pull/5498) [`85ba6de13`](https://github.com/gradio-app/gradio/commit/85ba6de136a45b3e92c74e410bb27e3cbe7138d7) - Adds the ability to build the frontend and backend of custom components in preparation for publishing to pypi using `gradio_component build`. Thanks [@pngwn](https://github.com/pngwn)!

### Fixes

- [#5498](https://github.com/gradio-app/gradio/pull/5498) [`85ba6de13`](https://github.com/gradio-app/gradio/commit/85ba6de136a45b3e92c74e410bb27e3cbe7138d7) - Reinstate types that were removed in error in #5832. Thanks [@pngwn](https://github.com/pngwn)!

## 1.8.0

### Features

- [#5627](https://github.com/gradio-app/gradio/pull/5627) [`b67115e8e`](https://github.com/gradio-app/gradio/commit/b67115e8e6e489fffd5271ea830211863241ddc5) - Lite: Make the Examples component display media files using pseudo HTTP requests to the Wasm server. Thanks [@whitphx](https://github.com/whitphx)!
- [#5886](https://github.com/gradio-app/gradio/pull/5886) [`121f25b2d`](https://github.com/gradio-app/gradio/commit/121f25b2d50a33e1e06721b79e20b4f5651987ba) - Lite: Fix is_self_host() to detect `127.0.0.1` as localhost as well. Thanks [@whitphx](https://github.com/whitphx)!

## 1.7.1

### Patch Changes

- Updated dependencies [[`796145e2c`](https://github.com/gradio-app/gradio/commit/796145e2c48c4087bec17f8ec0be4ceee47170cb)]:
  - @gradio/client@0.5.1
  - @gradio/file@0.2.1
  - @gradio/fileexplorer@0.2.1
  - @gradio/uploadbutton@0.0.11

## 1.7.0

### Highlights

#### new `FileExplorer` component ([#5672](https://github.com/gradio-app/gradio/pull/5672) [`e4a307ed6`](https://github.com/gradio-app/gradio/commit/e4a307ed6cde3bbdf4ff2f17655739addeec941e))

Thanks to a new capability that allows components to communicate directly with the server _without_ passing data via the value, we have created a new `FileExplorer` component.

This component allows you to populate the explorer by passing a glob, but only provides the selected file(s) in your prediction function.

Users can then navigate the virtual filesystem and select files which will be accessible in your predict function. This component will allow developers to build more complex spaces, with more flexible input options.

![output](https://github.com/pngwn/MDsveX/assets/12937446/ef108f0b-0e84-4292-9984-9dc66b3e144d)

For more information check the [`FileExplorer` documentation](https://gradio.app/docs/fileexplorer).

Thanks [@aliabid94](https://github.com/aliabid94)!

### Fixes

- [#5794](https://github.com/gradio-app/gradio/pull/5794) [`f096c3ae1`](https://github.com/gradio-app/gradio/commit/f096c3ae168c0df00f90fe131c1e48c572e0574b) - Throw helpful error when media devices are not found. Thanks [@hannahblair](https://github.com/hannahblair)!

## 1.6.4

### Features

- [#5124](https://github.com/gradio-app/gradio/pull/5124) [`6e56a0d9b`](https://github.com/gradio-app/gradio/commit/6e56a0d9b0c863e76c69e1183d9d40196922b4cd) - Lite: Websocket queueing. Thanks [@whitphx](https://github.com/whitphx)!

## 1.6.3

### Patch Changes

- Updated dependencies [[`abb5e9df4`](https://github.com/gradio-app/gradio/commit/abb5e9df47989b2c56c2c312d74944678f9f2d4e), [`e842a561a`](https://github.com/gradio-app/gradio/commit/e842a561af4394f8109291ee5725bcf74743e816), [`8f0fed857`](https://github.com/gradio-app/gradio/commit/8f0fed857d156830626eb48b469d54d211a582d2), [`502054848`](https://github.com/gradio-app/gradio/commit/502054848fdbe39fc03ec42445242b4e49b7affc), [`2a5b9e03b`](https://github.com/gradio-app/gradio/commit/2a5b9e03b15ea324d641fe6982f26d81b1ca7210)]:
  - @gradio/gallery@0.4.1
  - @gradio/chatbot@0.5.0
  - @gradio/dataframe@0.3.0
  - @gradio/markdown@0.3.0
  - @gradio/icons@0.2.0
  - @gradio/annotatedimage@0.2.1
  - @gradio/atoms@0.1.3
  - @gradio/audio@0.3.6
  - @gradio/code@0.2.1
  - @gradio/dropdown@0.3.1
  - @gradio/file@0.1.5
  - @gradio/form@0.0.6
  - @gradio/highlightedtext@0.3.2
  - @gradio/image@0.3.1
  - @gradio/json@0.1.1
  - @gradio/label@0.2.1
  - @gradio/model3d@0.2.3
  - @gradio/plot@0.2.1
  - @gradio/statustracker@0.2.1
  - @gradio/textbox@0.4.1
  - @gradio/timeseries@0.0.7
  - @gradio/upload@0.3.1
  - @gradio/video@0.0.10
  - @gradio/accordion@0.1.1
  - @gradio/box@0.0.5
  - @gradio/checkbox@0.2.1
  - @gradio/checkboxgroup@0.3.1
  - @gradio/colorpicker@0.1.3
  - @gradio/html@0.0.5
  - @gradio/number@0.3.1
  - @gradio/radio@0.3.1
  - @gradio/slider@0.2.1
  - @gradio/row@0.0.1
  - @gradio/button@0.2.1
  - @gradio/uploadbutton@0.0.8

## 1.6.2

### Features

- [#5721](https://github.com/gradio-app/gradio/pull/5721) [`84e03fe50`](https://github.com/gradio-app/gradio/commit/84e03fe506e08f1f81bac6d504c9fba7924f2d93) - Adds copy buttons to website, and better descriptions to API Docs. Thanks [@aliabd](https://github.com/aliabd)!

### Fixes

- [#5705](https://github.com/gradio-app/gradio/pull/5705) [`78e7cf516`](https://github.com/gradio-app/gradio/commit/78e7cf5163e8d205e8999428fce4c02dbdece25f) - ensure internal data has updated before dispatching `success` or `then` events. Thanks [@pngwn](https://github.com/pngwn)!
- [#5726](https://github.com/gradio-app/gradio/pull/5726) [`96c4b97c7`](https://github.com/gradio-app/gradio/commit/96c4b97c742311e90a87d8e8ee562c6ad765e9f0) - Adjust translation. Thanks [@ylhsieh](https://github.com/ylhsieh)!

## 1.6.1

### Patch Changes

- Updated dependencies [[`ee8eec1e5`](https://github.com/gradio-app/gradio/commit/ee8eec1e5e544a0127e0aa68c2522a7085b8ada5)]:
  - @gradio/markdown@0.2.2
  - @gradio/chatbot@0.4.1
  - @gradio/dataframe@0.2.4

## 1.6.0

### Features

- [#5639](https://github.com/gradio-app/gradio/pull/5639) [`e1874aff8`](https://github.com/gradio-app/gradio/commit/e1874aff814d13b23f3e59ef239cc13e18ad3fa7) - Add `gr.on` listener method. Thanks [@aliabid94](https://github.com/aliabid94)!
- [#5554](https://github.com/gradio-app/gradio/pull/5554) [`75ddeb390`](https://github.com/gradio-app/gradio/commit/75ddeb390d665d4484667390a97442081b49a423) - Accessibility Improvements. Thanks [@hannahblair](https://github.com/hannahblair)!

## 1.5.4

### Features

- [#5514](https://github.com/gradio-app/gradio/pull/5514) [`52f783175`](https://github.com/gradio-app/gradio/commit/52f7831751b432411e109bd41add4ab286023a8e) - refactor: Use package.json for version management. Thanks [@DarhkVoyd](https://github.com/DarhkVoyd)!

## 1.5.3

### Fixes

- [#5562](https://github.com/gradio-app/gradio/pull/5562) [`50d9747d0`](https://github.com/gradio-app/gradio/commit/50d9747d061962cff7f60a8da648bb3781794102) - chore(deps): update dependency iframe-resizer to v4.3.7. Thanks [@renovate](https://github.com/apps/renovate)!
- [#5550](https://github.com/gradio-app/gradio/pull/5550) [`4ed5902e7`](https://github.com/gradio-app/gradio/commit/4ed5902e7dda2d95cd43e4ccaaef520ddd8eba57) - Adding basque language. Thanks [@EkhiAzur](https://github.com/EkhiAzur)!

## 1.5.2

### Patch Changes

- Updated dependencies [[`a0cc9ac9`](https://github.com/gradio-app/gradio/commit/a0cc9ac931554e06dcb091158c9b9ac0cc580b6c)]:
  - @gradio/dropdown@0.2.2

## 1.5.1

### Patch Changes

- Updated dependencies [[`dc86e4a7`](https://github.com/gradio-app/gradio/commit/dc86e4a7e1c40b910c74558e6f88fddf9b3292bc), [`21f1db40`](https://github.com/gradio-app/gradio/commit/21f1db40de6d1717eba97a550e11422a457ba7e9)]:
  - @gradio/gallery@0.3.3
  - @gradio/image@0.2.3
  - @gradio/dropdown@0.2.1
  - @gradio/row@0.0.1
  - @gradio/video@0.0.7

## 1.5.0

### Features

- [#5505](https://github.com/gradio-app/gradio/pull/5505) [`9ee20f49`](https://github.com/gradio-app/gradio/commit/9ee20f499f62c1fe5af6b8f84918b3a334eb1c8d) - Validate i18n file names with ISO-639x. Thanks [@hannahblair](https://github.com/hannahblair)!
- [#5475](https://github.com/gradio-app/gradio/pull/5475) [`c60b89b0`](https://github.com/gradio-app/gradio/commit/c60b89b0a54758a27277f0a6aa20d0653647c7c8) - Adding Central Kurdish. Thanks [@Hrazhan](https://github.com/Hrazhan)!
- [#5400](https://github.com/gradio-app/gradio/pull/5400) [`d112e261`](https://github.com/gradio-app/gradio/commit/d112e2611b0fc79ecedfaed367571f3157211387) - Allow interactive input in `gr.HighlightedText`. Thanks [@hannahblair](https://github.com/hannahblair)!

## 1.4.3

### Patch Changes

- Updated dependencies [[`6e381c4f`](https://github.com/gradio-app/gradio/commit/6e381c4f146cc8177a4e2b8e39f914f09cd7ff0c)]:
  - @gradio/dataframe@0.2.2

## 1.4.2

### Fixes

- [#5447](https://github.com/gradio-app/gradio/pull/5447) [`7a4a89e5`](https://github.com/gradio-app/gradio/commit/7a4a89e5ca1dedb39e5366867501584b0c636bbb) - ensure iframe is correct size on spaces. Thanks [@pngwn](https://github.com/pngwn)!

## 1.4.1

### Patch Changes

- Updated dependencies [[`afac0006`](https://github.com/gradio-app/gradio/commit/afac0006337ce2840cf497cd65691f2f60ee5912), [`d14d63e3`](https://github.com/gradio-app/gradio/commit/d14d63e30c4af3f9c2a664fd11b0a01943a8300c), [`26fef8c7`](https://github.com/gradio-app/gradio/commit/26fef8c7f85a006c7e25cdbed1792df19c512d02)]:
  - @gradio/dataframe@0.2.0
  - @gradio/markdown@0.2.0
  - @gradio/statustracker@0.2.0
  - @gradio/theme@0.1.0
  - @gradio/textbox@0.2.0
  - @gradio/client@0.3.1
  - @gradio/chatbot@0.3.1
  - @gradio/accordion@0.0.4
  - @gradio/annotatedimage@0.1.2
  - @gradio/audio@0.3.2
  - @gradio/checkbox@0.1.3
  - @gradio/checkboxgroup@0.1.2
  - @gradio/code@0.1.2
  - @gradio/colorpicker@0.1.2
  - @gradio/dropdown@0.1.3
  - @gradio/file@0.1.2
  - @gradio/gallery@0.3.2
  - @gradio/highlightedtext@0.2.3
  - @gradio/html@0.0.4
  - @gradio/image@0.2.2
  - @gradio/json@0.0.5
  - @gradio/label@0.1.2
  - @gradio/model3d@0.2.1
  - @gradio/number@0.2.2
  - @gradio/plot@0.1.2
  - @gradio/radio@0.1.2
  - @gradio/slider@0.1.2
  - @gradio/timeseries@0.0.5
  - @gradio/video@0.0.6
  - @gradio/utils@0.1.1
  - @gradio/uploadbutton@0.0.5
  - @gradio/row@0.0.1
  - @gradio/atoms@0.1.2
  - @gradio/button@0.1.3
  - @gradio/form@0.0.5
  - @gradio/tabitem@0.0.4
  - @gradio/tabs@0.0.5
  - @gradio/box@0.0.4
  - @gradio/upload@0.2.1

## 1.4.0

### Features

- [#5267](https://github.com/gradio-app/gradio/pull/5267) [`119c8343`](https://github.com/gradio-app/gradio/commit/119c834331bfae60d4742c8f20e9cdecdd67e8c2) - Faster reload mode. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!
- [#5373](https://github.com/gradio-app/gradio/pull/5373) [`79d8f9d8`](https://github.com/gradio-app/gradio/commit/79d8f9d891901683c5a1b7486efb44eab2478c96) - Adds `height` and `zoom_speed` parameters to `Model3D` component, as well as a button to reset the camera position. Thanks [@abidlabs](https://github.com/abidlabs)!

## 1.3.2

### Patch Changes

- Updated dependencies [[`5f25eb68`](https://github.com/gradio-app/gradio/commit/5f25eb6836f6a78ce6208b53495a01e1fc1a1d2f), [`3341148c`](https://github.com/gradio-app/gradio/commit/3341148c109b5458cc88435d27eb154210efc472), [`df090e89`](https://github.com/gradio-app/gradio/commit/df090e89f74a16e4cb2b700a1e3263cabd2bdd91)]:
  - @gradio/highlightedtext@0.2.1
  - @gradio/chatbot@0.2.2
  - @gradio/checkbox@0.1.1

## 1.3.1

### Fixes

- [#5324](https://github.com/gradio-app/gradio/pull/5324) [`31996c99`](https://github.com/gradio-app/gradio/commit/31996c991d6bfca8cef975eb8e3c9f61a7aced19) - ensure login form has correct styles. Thanks [@pngwn](https://github.com/pngwn)!

## 1.3.0

### Highlights

#### Improve startup performance and markdown support ([#5279](https://github.com/gradio-app/gradio/pull/5279) [`fe057300`](https://github.com/gradio-app/gradio/commit/fe057300f0672c62dab9d9b4501054ac5d45a4ec))

##### Improved markdown support

We now have better support for markdown in `gr.Markdown` and `gr.Dataframe`. Including syntax highlighting and Github Flavoured Markdown. We also have more consistent markdown behaviour and styling.

##### Various performance improvements

These improvements will be particularly beneficial to large applications.

- Rather than attaching events manually, they are now delegated, leading to a significant performance improvement and addressing a performance regression introduced in a recent version of Gradio. App startup for large applications is now around twice as fast.
- Optimised the mounting of individual components, leading to a modest performance improvement during startup (~30%).
- Corrected an issue that was causing markdown to re-render infinitely.
- Ensured that the `gr.3DModel` does re-render prematurely.

Thanks [@pngwn](https://github.com/pngwn)!

#### Add `render` function to `<gradio-app>` ([#5158](https://github.com/gradio-app/gradio/pull/5158) [`804fcc05`](https://github.com/gradio-app/gradio/commit/804fcc058e147f283ece67f1f353874e26235535))

We now have an event `render` on the <gradio-app> web component, which is triggered once the embedded space has finished rendering.

```html
<script>
  function handleLoadComplete() {
    console.log("Embedded space has finished rendering");
  }
  const gradioApp = document.querySelector("gradio-app");
  gradioApp.addEventListener("render", handleLoadComplete);
</script>
```

Thanks [@hannahblair](https://github.com/hannahblair)!

### Features

- [#5215](https://github.com/gradio-app/gradio/pull/5215) [`fbdad78a`](https://github.com/gradio-app/gradio/commit/fbdad78af4c47454cbb570f88cc14bf4479bbceb) - Lazy load interactive or static variants of a component individually, rather than loading both variants regardless. This change will improve performance for many applications. Thanks [@pngwn](https://github.com/pngwn)!
- [#5216](https://github.com/gradio-app/gradio/pull/5216) [`4b58ea6d`](https://github.com/gradio-app/gradio/commit/4b58ea6d98e7a43b3f30d8a4cb6f379bc2eca6a8) - Update i18n tokens and locale files. Thanks [@hannahblair](https://github.com/hannahblair)!
- [#5219](https://github.com/gradio-app/gradio/pull/5219) [`e8fd4e4e`](https://github.com/gradio-app/gradio/commit/e8fd4e4ec68a6c974bc8c84b61f4a0ec50a85bc6) - Add `api_name` parameter to `gr.Interface`. Additionally, completely hide api page if show_api=False. Thanks [@freddyaboulton](https://github.com/freddyaboulton)!
- [#5264](https://github.com/gradio-app/gradio/pull/5264) [`46a2b600`](https://github.com/gradio-app/gradio/commit/46a2b600a7ff030a9ea1560b882b3bf3ad266bbc) - ensure translations for audio work correctly. Thanks [@hannahblair](https://github.com/hannahblair)!

### Fixes

- [#5285](https://github.com/gradio-app/gradio/pull/5285) [`cdfd4217`](https://github.com/gradio-app/gradio/commit/cdfd42174a9c777eaee9c1209bf8e90d8c7791f2) - Tweaks to `icon` parameter in `gr.Button()`. Thanks [@abidlabs](https://github.com/abidlabs)!
- [#5312](https://github.com/gradio-app/gradio/pull/5312) [`f769cb67`](https://github.com/gradio-app/gradio/commit/f769cb67149d8e209091508f06d87014acaed965) - only start listening for events after the components are mounted. Thanks [@pngwn](https://github.com/pngwn)!
- [#5276](https://github.com/gradio-app/gradio/pull/5276) [`502f1015`](https://github.com/gradio-app/gradio/commit/502f1015bf23b365bc32446dd2e549b0c5d0dc72) - Ensure `Blocks` translation copy renders correctly. Thanks [@hannahblair](https://github.com/hannahblair)!

## 1.2.0

### Highlights

#### Client.predict will now return the final output for streaming endpoints ([#5057](https://github.com/gradio-app/gradio/pull/5057) [`35856f8b`](https://github.com/gradio-app/gradio/commit/35856f8b54548cae7bd3b8d6a4de69e1748283b2))

### This is a breaking change (for gradio_client only)!

Previously, `Client.predict` would only return the first output of an endpoint that streamed results. This was causing confusion for developers that wanted to call these streaming demos via the client.

We realize that developers using the client don't know the internals of whether a demo streams or not, so we're changing the behavior of predict to match developer expectations.

Using `Client.predict` will now return the final output of a streaming endpoint. This will make it even easier to use gradio apps via the client.

Thanks [@freddyaboulton](https://github.com/freddyaboulton)!

### Features

- [#5025](https://github.com/gradio-app/gradio/pull/5025) [`6693660a`](https://github.com/gradio-app/gradio/commit/6693660a790996f8f481feaf22a8c49130d52d89) - Add download button to selected images in `Gallery`. Thanks [@hannahblair](https://github.com/hannahblair)!
- [#5046](https://github.com/gradio-app/gradio/pull/5046) [`5244c587`](https://github.com/gradio-app/gradio/commit/5244c5873c355cf3e2f0acb7d67fda3177ef8b0b) - Allow new lines in `HighlightedText` with `/n` and preserve whitespace. Thanks [@hannahblair](https://github.com/hannahblair)!
- [#5047](https://github.com/gradio-app/gradio/pull/5047) [`883ac364`](https://github.com/gradio-app/gradio/commit/883ac364f69d92128774ac446ce49bdf8415fd7b) - Add `step` param to `Number`. Thanks [@hannahblair](https://github.com/hannahblair)!
- [#5005](https://github.com/gradio-app/gradio/pull/5005) [`f5539c76`](https://github.com/gradio-app/gradio/commit/f5539c7618e31451420bd3228754774da14dc65f) - Enhancement: Add focus event to textbox and number component. Thanks [@JodyZ0203](https://github.com/JodyZ0203)!
- [#5136](https://github.com/gradio-app/gradio/pull/5136) [`eaa1ce14`](https://github.com/gradio-app/gradio/commit/eaa1ce14ac41de1c23321e93f11f1b03a2f3c7f4) - Enhancing Tamil Translation: Language Refinement 🌟. Thanks [@sanjaiyan-dev](https://github.com/sanjaiyan-dev)!

## 1.1.0

### Features

- [#4995](https://github.com/gradio-app/gradio/pull/4995) [`3f8c210b`](https://github.com/gradio-app/gradio/commit/3f8c210b01ef1ceaaf8ee73be4bf246b5b745bbf) - Implement left and right click in `Gallery` component and show implicit images in `Gallery` grid. Thanks [@hannahblair](https://github.com/hannahblair)!
- [#4993](https://github.com/gradio-app/gradio/pull/4993) [`dc07a9f9`](https://github.com/gradio-app/gradio/commit/dc07a9f947de44b419d8384987a02dcf94977851) - Bringing back the "Add download button for audio" PR by [@leuryr](https://github.com/leuryr). Thanks [@abidlabs](https://github.com/abidlabs)!
- [#4979](https://github.com/gradio-app/gradio/pull/4979) [`44ac8ad0`](https://github.com/gradio-app/gradio/commit/44ac8ad08d82ea12c503dde5c78f999eb0452de2) - Allow setting sketch color default. Thanks [@aliabid94](https://github.com/aliabid94)!