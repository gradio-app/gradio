# @self/spa

## 1.8.0-dev.1

### Features

- [#14076](https://github.com/gradio-app/gradio/pull/14076) [`46762e2`](https://github.com/gradio-app/gradio/commit/46762e2c6c43495be3271f08b8d7ae46496e4177) - Reduce Gradio's third-party dependencies.  Thanks @abidlabs!
- [#14088](https://github.com/gradio-app/gradio/pull/14088) [`e50bf71`](https://github.com/gradio-app/gradio/commit/e50bf71b58d00917affd92822de7341ddfb5fe12) - Replace the footer with a corner launcher on Blocks and gr.Server apps.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/theme@0.8.0-dev.0
- @gradio/client@2.8.0-dev.1
- @gradio/core@1.14.0-dev.1
- @self/build@0.7.0-dev.0

## 1.8.0-dev.0

### Features

- [#13585](https://github.com/gradio-app/gradio/pull/13585) [`8888208`](https://github.com/gradio-app/gradio/commit/88882080b380a00273e8d14e409c477cb07e9976) - Keep sessions (outputs, gr.State, running jobs) across refreshes, restarts and replicas.  Thanks @dawoodkhan82!
- [#14002](https://github.com/gradio-app/gradio/pull/14002) [`dd82f43`](https://github.com/gradio-app/gradio/commit/dd82f435ee94c05ab9cdf946861a95ab77e72a47) - Remove `gradio sketch` and the vibe editor.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/client@2.8.0-dev.0
- @gradio/core@1.14.0-dev.0

## 1.8.0

### Features

- [#14050](https://github.com/gradio-app/gradio/pull/14050) [`fda8037`](https://github.com/gradio-app/gradio/commit/fda8037b83f316454e96201dfad96e50944f8547) - Use the visitor's own HF token for run history buckets.  Thanks @dawoodkhan82!
- [#14059](https://github.com/gradio-app/gradio/pull/14059) [`5819440`](https://github.com/gradio-app/gradio/commit/5819440d425ff73d66ec7124289322c7333e4edd) - add console forwarding for embedded apps.  Thanks @pngwn!

### Dependency updates

- @gradio/client@2.8.0
- @gradio/core@1.14.0

## 1.7.2

### Fixes

- [#13941](https://github.com/gradio-app/gradio/pull/13941) [`12cc9d4`](https://github.com/gradio-app/gradio/commit/12cc9d4cca0ecfa3f7a70ce445e8481382833b5f) - Render streamed markdown block by block instead of rebuilding the whole message.  Thanks @hysts!

### Dependency updates

- @gradio/client@2.7.2
- @gradio/core@1.13.0

## 1.7.1

### Dependency updates

- @gradio/client@2.7.1

## 1.7.1

### Dependency updates

- @gradio/client@2.7.0
- @gradio/core@1.12.0

## 1.7.1

### Fixes

- [#13642](https://github.com/gradio-app/gradio/pull/13642) [`19cb8f7`](https://github.com/gradio-app/gradio/commit/19cb8f7bce14a7961cd4f81adb7f629c64df4988) - Align launch and event JavaScript execution.  Thanks @dawoodkhan82!
- [#13800](https://github.com/gradio-app/gradio/pull/13800) [`7542edb`](https://github.com/gradio-app/gradio/commit/7542edb7ab6f3d987af6e2d7948eda6d35d8f26f) - Fix Colab connections when share=False.  Thanks @abidlabs!

### Dependency updates

- @gradio/core@1.11.2
- @gradio/client@2.6.0

## 1.7.0

### Dependency updates

- @gradio/client@2.5.1

## 1.7.0

### Features

- [#13718](https://github.com/gradio-app/gradio/pull/13718) [`a9e8382`](https://github.com/gradio-app/gradio/commit/a9e8382c4f68e938b5fceef299d7539434c6063f) - Add browser-local run history and loading.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@2.5.0

## 1.6.0

### Features

- [#13601](https://github.com/gradio-app/gradio/pull/13601) [`0ee5cc8`](https://github.com/gradio-app/gradio/commit/0ee5cc80e2915e5a1b074c892490a62f165cd80d) - Preserve browser-visible proxy origins for frontend assets and API requests, and retain app-level FastAPI root paths.  Thanks @abidlabs!
- [#13329](https://github.com/gradio-app/gradio/pull/13329) [`7ac583a`](https://github.com/gradio-app/gradio/commit/7ac583a38a4c995d172033ff6e3700390201ff21) - Make builds go zoom zoom.  Thanks @pngwn!

### Dependency updates

- @gradio/client@2.4.0
- @gradio/theme@0.7.0
- @gradio/core@1.10.0
- @self/build@0.6.2

## 1.5.1

### Fixes

- [#13561](https://github.com/gradio-app/gradio/pull/13561) [`882df35`](https://github.com/gradio-app/gradio/commit/882df35e9eaa7b2fb8767e23f03c66c46ab66d78) - Fix `TypeError: this.app.$destroy is not a function` when embedding a Gradio app with the `<gradio-app>` web component.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@2.3.1
- @gradio/core@1.9.0

## 1.5.0

### Features

- [#13526](https://github.com/gradio-app/gradio/pull/13526) [`53cb4ca`](https://github.com/gradio-app/gradio/commit/53cb4cae1ec3521e9170d12867253516413ba37a) - Run `pnpm lint` and `pnpm ts:check` on CI.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@2.3.0
- @gradio/theme@0.6.2
- @gradio/core@1.8.0

## 1.4.2

### Dependency updates

- @gradio/client@2.2.2

## 1.4.2

### Fixes

- [#13450](https://github.com/gradio-app/gradio/pull/13450) [`dba4a16`](https://github.com/gradio-app/gradio/commit/dba4a168ce00c15497fd2b99a3364ebbb4842b72) - preserve head script execution order.  Thanks @hysts!

## 1.4.1

### Fixes

- [#13463](https://github.com/gradio-app/gradio/pull/13463) [`58088ad`](https://github.com/gradio-app/gradio/commit/58088ad1d75eee0f93ba1c02f427ee04f60847b4) - Self-host frontend assets so that Gradio works offline!.  Thanks @abidlabs!

### Dependency updates

- @gradio/core@1.6.0

## 1.4.0

### Features

- [#13366](https://github.com/gradio-app/gradio/pull/13366) [`10f43e0`](https://github.com/gradio-app/gradio/commit/10f43e0fe187aac9594f3a9765f8addc81b63ad1) - Offload traffic to static workers and use node as the proxy.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/client@2.2.1
- @gradio/core@1.5.1

## 1.3.1

### Dependency updates

- @gradio/core@1.5.0

## 1.3.1

### Fixes

- [#13239](https://github.com/gradio-app/gradio/pull/13239) [`9efdcb5`](https://github.com/gradio-app/gradio/commit/9efdcb57b46fc808dc55051a113154489fcc237d) - Reduce `gradio` package size by restoring frontend settings.  Thanks @abidlabs!
- [#13210](https://github.com/gradio-app/gradio/pull/13210) [`4005b93`](https://github.com/gradio-app/gradio/commit/4005b93dd59d7e0d144619986f01e900659b3d0b) - Fix ZeroGPU handling for `gr.Server`.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@2.2.0
- @gradio/core@1.4.2

## 1.3.0

### Features

- [#13151](https://github.com/gradio-app/gradio/pull/13151) [`c13daab`](https://github.com/gradio-app/gradio/commit/c13daab68aa40cb58f2c643a650b5db48e986935) - add test utils.  Thanks @pngwn!
- [#13150](https://github.com/gradio-app/gradio/pull/13150) [`9487b60`](https://github.com/gradio-app/gradio/commit/9487b60670f6532eaccb3251d15f5505fa23d4e3) - migrate dataframe to svelte 5.  Thanks @pngwn!

### Dependency updates

- @gradio/core@1.4.2

## 1.2.0

### Features

- [#12998](https://github.com/gradio-app/gradio/pull/12998) [`d5e1b8f`](https://github.com/gradio-app/gradio/commit/d5e1b8f6cb7473b70fc8c082589996d5e0402810) - use a real browser environment for unit tests.  Thanks @pngwn!

### Fixes

- [#13028](https://github.com/gradio-app/gradio/pull/13028) [`30af84c`](https://github.com/gradio-app/gradio/commit/30af84cdd100855999281de8720cbb6d58b48556) - Browser tests follow-up.  Thanks @pngwn!

### Dependency updates

- @gradio/core@1.4.1

## 1.1.0

### Features

- [#12879](https://github.com/gradio-app/gradio/pull/12879) [`c498688`](https://github.com/gradio-app/gradio/commit/c4986883b267570d76b442899c6fc09d14e3e222) - Ensure svelte version mismatches do not break custom components.  Thanks @pngwn!

### Fixes

- [#12970](https://github.com/gradio-app/gradio/pull/12970) [`7326ea3`](https://github.com/gradio-app/gradio/commit/7326ea312bee7ccdaf4a1e4e11ace8f11b607ca5) - remove new console logs.  Thanks @hannahblair!

### Dependency updates

- @gradio/core@1.4.0
- @self/build@0.6.0

## 1.0.3

### Dependency updates

- @gradio/client@2.1.0

## 1.0.3

### Fixes

- [#12797](https://github.com/gradio-app/gradio/pull/12797) [`6a0c6ea`](https://github.com/gradio-app/gradio/commit/6a0c6eae53931ec137c0b8379428acc8a7ea27c9) - Refactor translation logic.  Thanks @hannahblair!

### Dependency updates

- @gradio/core@1.2.0

## 1.0.2

### Dependency updates

- @gradio/client@2.0.4
- @gradio/core@1.1.3

## 1.0.2

### Dependency updates

- @gradio/client@2.0.3
- @gradio/theme@0.6.1
- @gradio/core@1.1.2
- @self/build@0.5.2

## 1.0.2

### Dependency updates

- @gradio/client@2.0.2
- @gradio/theme@0.6.0
- @gradio/core@1.1.1
- @self/build@0.5.1

## 1.0.2

### Dependency updates

- @gradio/client@2.0.1
- @gradio/core@1.1.0

## 1.0.2

### Fixes

- [#12494](https://github.com/gradio-app/gradio/pull/12494) [`251add4`](https://github.com/gradio-app/gradio/commit/251add42b69b0c1f6c96559e2ecdefc40def79f4) - JS unit test fix.  Thanks @dawoodkhan82!
- [#12508](https://github.com/gradio-app/gradio/pull/12508) [`0715279`](https://github.com/gradio-app/gradio/commit/0715279005cbd6fea3c8081996aa5afddbd27e34) - Fix custom `js` param.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/core@1.0.2

## 1.0.1

### Fixes

- [#12416](https://github.com/gradio-app/gradio/pull/12416) [`7e867fd`](https://github.com/gradio-app/gradio/commit/7e867fde9070849fb474a08544c72f2522a9cbe9) - Fix custom components for gradio 6.  Thanks @pngwn!
- [#12461](https://github.com/gradio-app/gradio/pull/12461) [`9a86e80`](https://github.com/gradio-app/gradio/commit/9a86e8064787029bc20b086c6f3191879f786e0f) - Fix Login Gradio 6.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/core@1.0.1

## 1.0.0

### Features

- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - Fix browser component tests
- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - Rename show_api
- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - Add default gradio style to custom html in spa mode
- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - Fix Reload Mode in 6.0
- [#11908](https://github.com/gradio-app/gradio/pull/11908) [`029034f`](https://github.com/gradio-app/gradio/commit/029034f7853ea018d110efe9b7e2ef7d1407091c) - Reduce files in build
- [#12438](https://github.com/gradio-app/gradio/pull/12438) [`25ffc03`](https://github.com/gradio-app/gradio/commit/25ffc0398f8feb43d817c02b2ab970c16de6d797) - Svelte5 migration and bugfix

## 1.0.0-dev.1

### Features

- [#12383](https://github.com/gradio-app/gradio/pull/12383) [`6505763`](https://github.com/gradio-app/gradio/commit/650576399bad10f03aaa03dd9437f03b47ba378b) - Fix Reload Mode in 6.0.  Thanks @freddyaboulton!
- [#12391](https://github.com/gradio-app/gradio/pull/12391) [`5ba7e1e`](https://github.com/gradio-app/gradio/commit/5ba7e1e7d502017551c5899db175bcc9c6fb5eaa) - Reduce files in build.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/core@1.0.0-dev.3
- @gradio/client@2.0.0-dev.2
- @self/build@0.5.0-dev.1

## 1.0.0-dev.0

### Dependency updates

- @gradio/theme@0.5.0-dev.0
- @gradio/core@1.0.0-dev.1
- @self/build@0.4.1-dev.0

## 1.0.0-dev.0

### Features

- [#12069](https://github.com/gradio-app/gradio/pull/12069) [`9de88ca`](https://github.com/gradio-app/gradio/commit/9de88ca470ce529366d259f0deaa955f658000b9) - Rename show_api.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/client@2.0.0-dev.1
- @gradio/core@1.0.0-dev.0

## 0.12.1

### Dependency updates

- @gradio/client@2.0.0-dev.0
- @gradio/core@0.29.2

## 0.12.1

### Dependency updates

- @gradio/client@1.19.1

## 0.12.1

### Fixes

- [#11972](https://github.com/gradio-app/gradio/pull/11972) [`cc27cd7`](https://github.com/gradio-app/gradio/commit/cc27cd765559a047efffe1073063cad0e071de0c) - Fix postMessage warning when running outside hugging face spaces.  Thanks @freddyaboulton!

## 0.12.0

### Features

- [#11858](https://github.com/gradio-app/gradio/pull/11858) [`3f8ea13`](https://github.com/gradio-app/gradio/commit/3f8ea13a8ca92abf0ad34392e403a449fda3c6c2) - remove lite.  Thanks @pngwn!
- [#11902](https://github.com/gradio-app/gradio/pull/11902) [`6d39644`](https://github.com/gradio-app/gradio/commit/6d39644ee1000b04728eb4909cee405e7ee3b5b2) - Add navbar visibility controls and customization options.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@1.19.0
- @gradio/core@0.29.0
- @self/build@0.4.0

## 0.11.0

### Features

- [#11833](https://github.com/gradio-app/gradio/pull/11833) [`a446fcb`](https://github.com/gradio-app/gradio/commit/a446fcba6f3fe59c32194beb7f27fb6f80b61347) - Add gr.Navbar component for multipage apps.  Thanks @abidlabs!

### Fixes

- [#11749](https://github.com/gradio-app/gradio/pull/11749) [`70f4532`](https://github.com/gradio-app/gradio/commit/70f4532a4dc7576dbdbe1d0a43a05644a0dfcf43) - fix various iFrame related UI issues when deploying to spaces.  Thanks @pngwn!

### Dependency updates

- @gradio/core@0.28.0
- @gradio/client@1.18.0
- @self/build@0.3.0

## 0.10.3

### Dependency updates

- @gradio/client@1.17.1
- @gradio/core@0.27.0

## 0.10.3

### Dependency updates

- @gradio/client@1.17.0
- @gradio/core@0.26.0

## 0.10.3

### Dependency updates

- @gradio/client@1.16.0
- @gradio/core@0.25.0

## 0.10.3

### Dependency updates

- @gradio/client@1.15.7
- @gradio/core@0.24.0

## 0.10.3

### Fixes

- [#11632](https://github.com/gradio-app/gradio/pull/11632) [`8f19bff`](https://github.com/gradio-app/gradio/commit/8f19bffd04a73d4fc1080f5854caa0361516f3af) - ensure i18n is initialised before displaying localised loading text.  Thanks @pngwn!

### Dependency updates

- @gradio/core@0.23.2

## 0.10.2

### Fixes

- [#11595](https://github.com/gradio-app/gradio/pull/11595) [`801f288`](https://github.com/gradio-app/gradio/commit/801f2887b95393c406aef57f0b0c7344753b03c6) - Ensure initial `Loading` text is translated in SPA mode.  Thanks @hannahblair!

### Dependency updates

- @gradio/core@0.23.1

## 0.10.1

### Features

- [#11543](https://github.com/gradio-app/gradio/pull/11543) [`ac95ac0`](https://github.com/gradio-app/gradio/commit/ac95ac0d8c2e65d1632376e632fb7d16131334b6) - Connection handling messaging.  Thanks @aliabid94!

### Dependency updates

- @gradio/core@0.23.0
- @gradio/client@1.15.6

## 0.10.0

### Features

- [#11572](https://github.com/gradio-app/gradio/pull/11572) [`552a5eb`](https://github.com/gradio-app/gradio/commit/552a5ebf9beb5d543f82a24a546daaf9ad3d88b1) - handle i18n error when browsers aren't set to en.  Thanks @hannahblair!

### Dependency updates

- @gradio/core@0.22.0

## 0.9.1

### Features

- [#11539](https://github.com/gradio-app/gradio/pull/11539) [`6b6d95b`](https://github.com/gradio-app/gradio/commit/6b6d95b6409f9136233ba1d4f55a1cab9e040070) - Update @huggingface/space-header to 1.0.4.  Thanks @aayush4vedi!

## 0.9.0

### Features

- [#11427](https://github.com/gradio-app/gradio/pull/11427) [`6b2bcd0`](https://github.com/gradio-app/gradio/commit/6b2bcd097ae5ef999a7fb273ecf7c7e4c0eab305) - Improve load times of the Gradio front-end.  Thanks @pngwn!
- [#11511](https://github.com/gradio-app/gradio/pull/11511) [`1a99336`](https://github.com/gradio-app/gradio/commit/1a99336043076e7b0a4c4b07f97082f0361882f4) - Fix SSR.  Thanks @pngwn!

### Dependency updates

- @gradio/client@1.15.5
- @gradio/core@0.21.0

## 0.8.5

### Fixes

- [#11421](https://github.com/gradio-app/gradio/pull/11421) [`c2acf6e`](https://github.com/gradio-app/gradio/commit/c2acf6e33025fe7bbfe0660c182006651cc95090) - Preserve value in reload mode.  Thanks @aliabid94!

### Dependency updates

- @gradio/client@1.15.4
- @gradio/core@0.20.0

## 0.8.4

### Dependency updates

- @gradio/core@0.19.3

## 0.8.4

### Fixes

- [#11387](https://github.com/gradio-app/gradio/pull/11387) [`8245afc`](https://github.com/gradio-app/gradio/commit/8245afc669501e1e5f0d619f452455f68a3b7667) - Define root URL in frontend.  Thanks @aliabid94!

### Dependency updates

- @gradio/client@1.15.3
- @gradio/core@0.19.3

## 0.8.3

### Fixes

- [#11379](https://github.com/gradio-app/gradio/pull/11379) [`546008c`](https://github.com/gradio-app/gradio/commit/546008c9c3e460e736da3feae0027b2b7b583e1e) - Fixes hardcoded HTTP protocol in dev reload.  Thanks @mtojek!

### Dependency updates

- @gradio/core@0.19.2

## 0.8.2

### Fixes

- [#11338](https://github.com/gradio-app/gradio/pull/11338) [`b31c3ed`](https://github.com/gradio-app/gradio/commit/b31c3edef97373b96f188072d5bb16db9d690261) - Fix Reload Mode when using gr.render.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/client@1.15.2
- @gradio/core@0.19.1

## 0.8.1

### Dependency updates

- @gradio/core@0.19.0

## 0.8.1

### Dependency updates

- @gradio/client@1.15.1
- @gradio/core@0.18.1

## 0.8.1

### Dependency updates

- @gradio/core@0.18.0

## 0.8.1

### Dependency updates

- @gradio/client@1.15.0
- @gradio/core@0.17.0

## 0.8.1

### Dependency updates

- @gradio/core@0.16.1

## 0.8.1

### Dependency updates

- @gradio/core@0.16.0

## 0.8.1

### Dependency updates

- @gradio/core@0.15.1

## 0.8.1

### Dependency updates

- @gradio/core@0.15.0

## 0.8.1

### Dependency updates

- @gradio/core@0.14.1

## 0.8.1

### Dependency updates

- @gradio/client@1.14.2
- @gradio/core@0.14.0

## 0.8.1

### Fixes

- [#10968](https://github.com/gradio-app/gradio/pull/10968) [`238702a`](https://github.com/gradio-app/gradio/commit/238702a709c23f9c1b6302eb143c7cb71a3a066b) - Fix Default meta social tags + Add ability to override existing meta tags.  Thanks @dawoodkhan82!

### Dependency updates

- @gradio/core@0.14.0

## 0.8.0

### Dependency updates

- @gradio/core@0.13.2

## 0.8.0

### Dependency updates

- @gradio/wasm@0.18.1
- @gradio/client@1.14.1
- @gradio/core@0.13.2

## 0.8.0

### Features

- [#10834](https://github.com/gradio-app/gradio/pull/10834) [`c05610c`](https://github.com/gradio-app/gradio/commit/c05610c87dd7f9e9fe5d0aed2fe93e40fdd32648) - Add Deep Links.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/client@1.14.0
- @gradio/core@0.13.1
- @gradio/wasm@0.18.0

## 0.7.0

### Dependency updates

- @gradio/core@0.13.0

## 0.7.0

### Dependency updates

- @gradio/client@1.13.1
- @gradio/wasm@0.17.4
- @gradio/core@0.12.1

## 0.7.0

### Dependency updates

- @gradio/client@1.13.0
- @gradio/core@0.12.0

## 0.7.0

### Dependency updates

- @gradio/core@0.11.1

## 0.7.0

### Features

- [#10569](https://github.com/gradio-app/gradio/pull/10569) [`bd4895a`](https://github.com/gradio-app/gradio/commit/bd4895a95a29fa1f0d12fefde26a82a1d60954e9) - Update Lite to support multi-page apps.  Thanks @whitphx!

### Dependency updates

- @gradio/core@0.11.0

## 0.6.1

### Fixes

- [#10608](https://github.com/gradio-app/gradio/pull/10608) [`b8fada8`](https://github.com/gradio-app/gradio/commit/b8fada87724cdc76b5862f84a1025f7da151db42) - [ZeroGPU] Handshake-based postMessage part.2 (non-SSR mode).  Thanks @cbensimon!

### Dependency updates

- @gradio/core@0.10.1

## 0.6.0

### Dependency updates

- @gradio/theme@0.4.0
- @gradio/client@1.12.0
- @gradio/core@0.10.0
- @gradio/wasm@0.17.3
- @self/build@0.2.1

## 0.6.0

### Features

- [#10433](https://github.com/gradio-app/gradio/pull/10433) [`2e8dc74`](https://github.com/gradio-app/gradio/commit/2e8dc74f751be02f7217f78d241806b42fcdca04) - Allow building multipage Gradio apps.  Thanks @aliabid94!

### Dependency updates

- @gradio/client@1.11.0
- @gradio/core@0.9.0

## 0.5.0

### Dependency updates

- @gradio/wasm@0.17.2
- @gradio/core@0.8.0

## 0.5.0

### Dependency updates

- @gradio/wasm@0.17.1
- @gradio/core@0.7.0

## 0.5.0

### Features

- [#10341](https://github.com/gradio-app/gradio/pull/10341) [`b0cf92f`](https://github.com/gradio-app/gradio/commit/b0cf92f03ba29f29fa540de8c5803a7263df0106) - PWA icon customization.  Thanks @whitphx!

### Dependency updates

- @gradio/wasm@0.17.0
- @gradio/core@0.7.0

## 0.4.0

### Dependency updates

- @gradio/client@1.10.0
- @gradio/core@0.6.1

## 0.4.0

### Features

- [#10187](https://github.com/gradio-app/gradio/pull/10187) [`64d1864`](https://github.com/gradio-app/gradio/commit/64d1864f8fb6f2d0b274fcf7bd47bdb1f6a77980) - `manifest json` for PWA.  Thanks @whitphx!

### Dependency updates

- @gradio/client@1.9.0
- @gradio/wasm@0.16.0
- @gradio/core@0.6.0

## 0.3.0

### Dependency updates

- @gradio/core@0.5.0

## 0.3.0

### Dependency updates

- @gradio/core@0.4.1

## 0.3.0

### Features

- [#9950](https://github.com/gradio-app/gradio/pull/9950) [`fc06fe4`](https://github.com/gradio-app/gradio/commit/fc06fe41f015678a0545f4e5c99f6ae2704f0031) - Add ability to read and write from LocalStorage.  Thanks @abidlabs!

### Dependency updates

- @gradio/client@1.8.0
- @gradio/core@0.4.0

## 0.2.0

### Dependency updates

- @gradio/wasm@0.15.0
- @gradio/core@0.3.0

## 0.2.0

### Dependency updates

- @gradio/client@1.7.1
- @gradio/core@0.2.1

## 0.2.0

### Dependency updates

- @self/build@0.2.0
- @gradio/core@0.2.1

## 0.2.0

### Features

- [#9681](https://github.com/gradio-app/gradio/pull/9681) [`2ed2361`](https://github.com/gradio-app/gradio/commit/2ed236187a9aab18e17fc4a8079eddef7dd195a5) - Allow setting title in gr.Info/Warning/Error.  Thanks @ABucket!

### Dependency updates

- @gradio/client@1.7.0
- @gradio/wasm@0.14.2
- @self/build@0.1.1
- @gradio/core@0.2.0

## 0.1.0

### Dependency updates

- @gradio/wasm@0.14.1
- @gradio/core@0.1.1

## 0.1.0

### Dependency updates

- @gradio/core@0.1.1

## 0.1.0

### Features

- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - SSR e2e + fixes
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Fix reload mode and streaming in 5.0 dev
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Fix custom component CLI on main/5.0
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - add local fonts and update themes
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Remove lite/theme.css from the Git-managed file tree
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Fix reload mode
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Fix plots
- [#8843](https://github.com/gradio-app/gradio/pull/8843) [`6f95286`](https://github.com/gradio-app/gradio/commit/6f95286337459efbccb95c9cfac63355669df9ee) - Ssr part 2

## 0.1.0-beta.3

### Features

- [#9590](https://github.com/gradio-app/gradio/pull/9590) [`e853c41`](https://github.com/gradio-app/gradio/commit/e853c413583d91186aef3aceb0849d0ec0494834) - SSR e2e + fixes.  Thanks @pngwn!
- [#9482](https://github.com/gradio-app/gradio/pull/9482) [`bd6c5f2`](https://github.com/gradio-app/gradio/commit/bd6c5f237b0631d86273c7684c3bf2b1011992a3) - Fix custom component CLI on main/5.0.  Thanks @freddyaboulton!
- [#9576](https://github.com/gradio-app/gradio/pull/9576) [`430a26a`](https://github.com/gradio-app/gradio/commit/430a26a4fbcbabb5e9ddb6173bf658a00960e88e) - Fix reload mode.  Thanks @freddyaboulton!

### Dependency updates

- @gradio/core@0.1.0-beta.6
- @self/build@0.1.0-beta.3

## 0.1.0-beta.2

### Dependency updates

- @gradio/client@1.6.0-beta.4
- @gradio/core@0.1.0-beta.5

## 0.1.0-beta.2

### Dependency updates

- @gradio/core@0.1.0-beta.4

## 0.1.0-beta.2

### Features

- [#9464](https://github.com/gradio-app/gradio/pull/9464) [`3ac5d9c`](https://github.com/gradio-app/gradio/commit/3ac5d9c972576d82bc365a6532e6e12f55441a30) - Fix plots.  Thanks @pngwn!

### Dependency updates

- @gradio/wasm@0.14.0-beta.3
- @gradio/core@0.1.0-beta.4

## 0.1.0-beta.1

### Dependency updates

- @gradio/core@0.1.0-beta.3

## 0.1.0-beta.1

### Dependency updates

- @gradio/client@1.6.0-beta.3
- @gradio/core@0.1.0-beta.3

## 0.1.0-beta.1

### Features

- [#9339](https://github.com/gradio-app/gradio/pull/9339) [`4c8c6f2`](https://github.com/gradio-app/gradio/commit/4c8c6f2fe603081941c5fdc43f48a0632b9f31ad) - Ssr part 2.  Thanks @pngwn!
- [#9269](https://github.com/gradio-app/gradio/pull/9269) [`e05f568`](https://github.com/gradio-app/gradio/commit/e05f568f47e9fa33ef91dbbe5cc477d32762bc36) - Fix reload mode and streaming in 5.0 dev.  Thanks @freddyaboulton!
- [#9367](https://github.com/gradio-app/gradio/pull/9367) [`1c94328`](https://github.com/gradio-app/gradio/commit/1c94328cfe6ce0676c3850f5e9da5bcabf9ee570) - add local fonts and update themes.  Thanks @hannahblair!
- [#9335](https://github.com/gradio-app/gradio/pull/9335) [`b543465`](https://github.com/gradio-app/gradio/commit/b543465d06d7d1b399c4d0755da05e022611a97f) - Remove lite/theme.css from the Git-managed file tree.  Thanks @whitphx!

### Dependency updates

- @gradio/wasm@0.14.0-beta.2
- @gradio/client@1.6.0-beta.2
- @gradio/core@0.1.0-beta.2
- @self/build@0.1.0-beta.2

## 0.0.3-beta.0

### Dependency updates

- @gradio/client@1.6.0-beta.1
- @gradio/wasm@0.13.1-beta.1
- @gradio/theme@0.3.0-beta.1

## 0.0.3

### Fixes

- [#9163](https://github.com/gradio-app/gradio/pull/9163) [`2b6cbf2`](https://github.com/gradio-app/gradio/commit/2b6cbf25908e42cf027324e54ef2cc0baad11a91) - fix exports and generate types.  Thanks @pngwn!

### Dependency updates

- @gradio/wasm@0.13.1
- @gradio/client@1.5.2
- @gradio/theme@0.2.5

## 0.0.2

### Features

- [#9118](https://github.com/gradio-app/gradio/pull/9118) [`e1c404d`](https://github.com/gradio-app/gradio/commit/e1c404da1143fb52b659d03e028bdba1badf443d) - setup npm-previews of all packages.  Thanks @pngwn!
- [#9102](https://github.com/gradio-app/gradio/pull/9102) [`efdc323`](https://github.com/gradio-app/gradio/commit/efdc3231a7bde38cfe45d10086d0d36a24c1b9b4) - Initial SSR refactor.  Thanks @pngwn!

### Dependency updates

- @gradio/client@1.5.1
- @gradio/theme@0.2.4
- @gradio/wasm@0.13.0