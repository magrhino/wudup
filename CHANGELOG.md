# Changelog

All notable changes to WUD-Updater are documented here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com) and versions follow
[Semantic Versioning](https://semver.org).

## [0.70.0](https://github.com/magrhino/wudup/compare/v0.69.1...v0.70.0) (2026-12-29)


### Features

* **db:** back up the database before schema upgrades ([#1068](https://github.com/magrhino/wudup/issues/1068)) ([8d44fd5](https://github.com/magrhino/wudup/commit/8d44fd5fea91fb829b64fb71a156a7d1c4c9ce05))
* **release-notes:** cover every release between installed and target ([#1075](https://github.com/magrhino/wudup/issues/1075)) ([2dee224](https://github.com/magrhino/wudup/commit/2dee22450988b5822ca25d3659d04aa7e6297297)), refs [#984](https://github.com/magrhino/wudup/issues/984)
* **webui:** add optional Claude risk checks for pending updates ([#1077](https://github.com/magrhino/wudup/issues/1077)) ([353035f](https://github.com/magrhino/wudup/commit/353035f6ecfd65f09700cde9c7e0c2e709f6b443))


### Bug Fixes

* **examples:** pin WUD and restart long-running services ([#1062](https://github.com/magrhino/wudup/issues/1062)) ([2ffdbdd](https://github.com/magrhino/wudup/commit/2ffdbdd752dbeb70dcce3b404a74a5a629a6650b))
* **init:** write usable log paths and hardened WebUI options ([#1064](https://github.com/magrhino/wudup/issues/1064)) ([e1b47ee](https://github.com/magrhino/wudup/commit/e1b47eeff26651d0577543828838dadd79a471e6))
* **release-notes:** back off scheduled Discord sends after failures ([#1065](https://github.com/magrhino/wudup/issues/1065)) ([b20b82b](https://github.com/magrhino/wudup/commit/b20b82b278f010cdc2709e435f0e856031683803))
* **release-notes:** keep last good notes when a refresh fails ([#1067](https://github.com/magrhino/wudup/issues/1067)) ([6e5995f](https://github.com/magrhino/wudup/commit/6e5995f4242bb79655a2eb4010b644368b7cf8eb))
* **release-notes:** reduce false breaking-change flags ([#1061](https://github.com/magrhino/wudup/issues/1061)) ([ab4c9d2](https://github.com/magrhino/wudup/commit/ab4c9d22a9c1c80e028355f12d1ae963146512b0))
* **release-notes:** stop repeating Docker inspect errors on every poll ([#1063](https://github.com/magrhino/wudup/issues/1063)) ([82b2e92](https://github.com/magrhino/wudup/commit/82b2e926e7f28a017ee3819fc9cb9ce1a17c43ec))
* **scheduler:** keep one blocked stack from stopping other scheduled updates ([#1066](https://github.com/magrhino/wudup/issues/1066)) ([1e88618](https://github.com/magrhino/wudup/commit/1e886183f07e1cf310236a2f3ba1f30d2dc48e2e))
* **updater:** recover services and history after a killed update ([#1074](https://github.com/magrhino/wudup/issues/1074)) ([3880418](https://github.com/magrhino/wudup/commit/38804180a54e8a87de862e3f82da80234224f3d1))
* **webui:** keep the Docker proxy and updated stacks out of bulk updates ([#1059](https://github.com/magrhino/wudup/issues/1059)) ([0b91684](https://github.com/magrhino/wudup/commit/0b916845d8ba1af998a439e19264cfc65ab2c958))


### Dependencies

* **deps-dev:** bump @playwright/test ([#1081](https://github.com/magrhino/wudup/issues/1081)) ([8c20d06](https://github.com/magrhino/wudup/commit/8c20d069acfe2eb54b67bd983ba80c20ab98a417))
* **deps-dev:** bump the python-development group across 1 directory with 2 updates ([#1079](https://github.com/magrhino/wudup/issues/1079)) ([dd69f15](https://github.com/magrhino/wudup/commit/dd69f15a3117c33f6a6c2fc23bb2ae4d3271851b))
* **deps:** bump the github-actions group with 3 updates ([#1082](https://github.com/magrhino/wudup/issues/1082)) ([c90e23b](https://github.com/magrhino/wudup/commit/c90e23b9554fe7abf6268a0c1b373ebe2af0a313))
* **deps:** bump the npm-production group across 1 directory with 5 updates ([#1080](https://github.com/magrhino/wudup/issues/1080)) ([1b50b18](https://github.com/magrhino/wudup/commit/1b50b1880795d66187bedb58d8bb42a833b20365))
* **deps:** bump the python-production group with 5 updates ([#1078](https://github.com/magrhino/wudup/issues/1078)) ([357074d](https://github.com/magrhino/wudup/commit/357074d0f8c31aba0cf00289b130cc889a6b510b))

## [0.69.1](https://github.com/magrhino/wudup/compare/v0.69.0...v0.69.1) (2026-12-22)


### Bug Fixes

* **digest-verifier:** refresh expired registry tokens and report fallback ([#1022](https://github.com/magrhino/wudup/issues/1022)) ([6c5b600](https://github.com/magrhino/wudup/commit/6c5b600006ef9c2687e7317195ac11895954e821)), refs [#821](https://github.com/magrhino/wudup/issues/821)
* **docker:** bump Trivy to 0.77.0 and fast-track its Renovate updates ([#1041](https://github.com/magrhino/wudup/issues/1041)) ([8f5aedb](https://github.com/magrhino/wudup/commit/8f5aedb73887ead245cf993fb2e286bc23414790))
* **doctor:** give setup advice that works on Compose installs ([#1026](https://github.com/magrhino/wudup/issues/1026)) ([e9ee52d](https://github.com/magrhino/wudup/commit/e9ee52d92dd1b9fef54bb63f441aee351d7bc87a))
* **onboarding:** keep the setup checklist on new installs until dismissed ([#1027](https://github.com/magrhino/wudup/issues/1027)) ([b1053f0](https://github.com/magrhino/wudup/commit/b1053f0df935a688697d553096f55934cfdff4cc))
* **release-notes:** include linked changelog sections in release notes ([#1004](https://github.com/magrhino/wudup/issues/1004)) ([715e38a](https://github.com/magrhino/wudup/commit/715e38aa69e1ccc3e1a355f4ace5990e69b4e39e))
* **scheduler:** keep auto-updates to the services that opted in ([#1029](https://github.com/magrhino/wudup/issues/1029)) ([ed1ede1](https://github.com/magrhino/wudup/commit/ed1ede1ae344b1f545d7328538f37b752291fcf1))
* **security:** renew image scan exception for x/net CVE-2026-78661 ([#1021](https://github.com/magrhino/wudup/issues/1021)) ([f0a5683](https://github.com/magrhino/wudup/commit/f0a5683385c0a6f999c5d3067f33bdd41ec8bc5d))
* **security:** unblock image scans for Go 1.27.5 CVEs ([#1047](https://github.com/magrhino/wudup/issues/1047)) ([be07c7c](https://github.com/magrhino/wudup/commit/be07c7c2f7138b9313a68a244b978105dac57f32))
* **self-update:** check the version of the exact pulled image ([#1033](https://github.com/magrhino/wudup/issues/1033)) ([3ebe252](https://github.com/magrhino/wudup/commit/3ebe252383ece07d1e4c068a4ed054f0f7a5e22c))
* **self-update:** report success only when the new release is pulled ([#1025](https://github.com/magrhino/wudup/issues/1025)) ([73d0d82](https://github.com/magrhino/wudup/commit/73d0d82c10b199e12c8526d024638ff27fd116ca)), refs [#806](https://github.com/magrhino/wudup/issues/806) [#816](https://github.com/magrhino/wudup/issues/816)
* **updater:** block updates that would move app data or blank settings ([#1032](https://github.com/magrhino/wudup/issues/1032)) ([d956645](https://github.com/magrhino/wudup/commit/d956645d181b8c0580510963d3a36d36ab7e3ec9))
* **updater:** leave containers alone when an update fails early ([#1030](https://github.com/magrhino/wudup/issues/1030)) ([01443c3](https://github.com/magrhino/wudup/commit/01443c3cc290b9495567335d71e06a8dc61a7047))
* **updater:** match official Docker Hub images by their short name ([#1028](https://github.com/magrhino/wudup/issues/1028)) ([1ebc8fc](https://github.com/magrhino/wudup/commit/1ebc8fc2e8396e4894072cdb55d5501c1f8349f0))
* **updater:** retry rate-limited tag checks and record their failures ([#1036](https://github.com/magrhino/wudup/issues/1036)) ([c5ce8df](https://github.com/magrhino/wudup/commit/c5ce8dfd24bc4729b7a69ced91d79bb42d27d0d3))
* **web-auth:** answer 503 when the database is busy and skip the schema write lock on reads ([#1013](https://github.com/magrhino/wudup/issues/1013)) ([3257e35](https://github.com/magrhino/wudup/commit/3257e358dd8f3c03e8f3ab4054a709f37d74f9a5))
* **web:** say which service an update choice or blocked check is about ([#1045](https://github.com/magrhino/wudup/issues/1045)) ([b22a017](https://github.com/magrhino/wudup/commit/b22a017c613fe5f26733e47d55ac591dc663f005))
* **webui:** explain read-only mode and sign-in errors ([#1031](https://github.com/magrhino/wudup/issues/1031)) ([5d678f8](https://github.com/magrhino/wudup/commit/5d678f8269e29c99655318d9a5db2f73904d5e73))
* **webui:** improve accessibility, narrow layouts, and load size ([#1046](https://github.com/magrhino/wudup/issues/1046)) ([8726e99](https://github.com/magrhino/wudup/commit/8726e99179eba63ac7807614cb80cd8a0dd9e40c))
* **webui:** report job failures accurately ([#1023](https://github.com/magrhino/wudup/issues/1023)) ([e84e202](https://github.com/magrhino/wudup/commit/e84e202d02ec6fd937d6a8c44f4c776e208dff61))
* **webui:** show apply refusals in the review and bound API requests ([#1024](https://github.com/magrhino/wudup/issues/1024)) ([039307b](https://github.com/magrhino/wudup/commit/039307b2c9fc56800fbaac4b877e54651d1ae1b8)), refs [#882](https://github.com/magrhino/wudup/issues/882) [#925](https://github.com/magrhino/wudup/issues/925)
* **webui:** surface WUD rescan and update stale-entry guidance ([#1007](https://github.com/magrhino/wudup/issues/1007)) ([5a047e7](https://github.com/magrhino/wudup/commit/5a047e7fffcdf8023972c9a2aac116c742c4049d))


### Performance Improvements

* **web-auth:** run require_auth session lookup off the event loop ([#1010](https://github.com/magrhino/wudup/issues/1010)) ([7c1fd8b](https://github.com/magrhino/wudup/commit/7c1fd8b302c652c648e8c227a220bebd5968eaf5))
* **web:** check registry tags and render stacks in parallel ([#1042](https://github.com/magrhino/wudup/issues/1042)) ([2dadfdf](https://github.com/magrhino/wudup/commit/2dadfdf69db47e8088659da0d5591f7c8e9ce585))
* **webui:** replan once after every update-stream choice ([#1044](https://github.com/magrhino/wudup/issues/1044)) ([485a7dd](https://github.com/magrhino/wudup/commit/485a7ddc17bba317dd5c464b29000cf3d2700d58))


### Dependencies

* **deps-dev:** bump @vitest/coverage-v8 ([#1019](https://github.com/magrhino/wudup/issues/1019)) ([197172f](https://github.com/magrhino/wudup/commit/197172ff5927380dfe994ba5af8e3d3ceff28bdd))
* **deps-dev:** bump the npm-development group across 1 directory with 3 updates ([#1056](https://github.com/magrhino/wudup/issues/1056)) ([09491c0](https://github.com/magrhino/wudup/commit/09491c0c826be73ff8a034cc5c0167b030f0ef07))
* **deps-dev:** bump the npm-development group across 1 directory with 4 updates ([#1040](https://github.com/magrhino/wudup/issues/1040)) ([4de2a67](https://github.com/magrhino/wudup/commit/4de2a67ec2d204a9fcc68baa5fa82e83953260bb))
* **deps-dev:** bump the python-development group across 1 directory with 2 updates ([#1017](https://github.com/magrhino/wudup/issues/1017)) ([00179c6](https://github.com/magrhino/wudup/commit/00179c6a7d8cfa6e6be02e8ddbe3e8aa661a096d))
* **deps-dev:** bump the python-development group across 1 directory with 3 updates ([#1053](https://github.com/magrhino/wudup/issues/1053)) ([6698cd0](https://github.com/magrhino/wudup/commit/6698cd0a85d1d191cd227e9518281594c1d9721d))
* **deps:** bump step-security/harden-runner ([#1043](https://github.com/magrhino/wudup/issues/1043)) ([2ef1358](https://github.com/magrhino/wudup/commit/2ef1358e822bcb71a5bafb459a0eea17d7d6a588))
* **deps:** bump the github-actions group across 1 directory with 4 updates ([#1057](https://github.com/magrhino/wudup/issues/1057)) ([1632534](https://github.com/magrhino/wudup/commit/1632534427f1d15fd7a28c7532876a17efe5e933))
* **deps:** bump the npm-production group across 1 directory with 3 updates ([#1018](https://github.com/magrhino/wudup/issues/1018)) ([fbfb7a7](https://github.com/magrhino/wudup/commit/fbfb7a73cf16fdc667095c96fbf5eed5c6f706ae))
* **deps:** bump the npm-production group in /webui with 3 updates ([#1054](https://github.com/magrhino/wudup/issues/1054)) ([579f787](https://github.com/magrhino/wudup/commit/579f78798d2c532a2005a81e30384d2486dcf2ce))
* **deps:** bump the npm-production group in /webui with 4 updates ([#1038](https://github.com/magrhino/wudup/issues/1038)) ([b518149](https://github.com/magrhino/wudup/commit/b5181491d289792df10f099f5f1d57954f498588))
* **deps:** bump the python-production group with 3 updates ([#1052](https://github.com/magrhino/wudup/issues/1052)) ([dd06568](https://github.com/magrhino/wudup/commit/dd0656820cb24d702a29b7d25197dc927506b2f1))
* **deps:** bump the python-production group with 4 updates ([#1037](https://github.com/magrhino/wudup/issues/1037)) ([4fb3d69](https://github.com/magrhino/wudup/commit/4fb3d69b098fcca8326cdc1f7c9d3bbb68fe0891))
* **deps:** bump uvicorn ([#1016](https://github.com/magrhino/wudup/issues/1016)) ([683d1b6](https://github.com/magrhino/wudup/commit/683d1b68049247a072f56aa88579f4dc4d1bd065))
* **deps:** update docker docker tag to v29.10.2 ([#1034](https://github.com/magrhino/wudup/issues/1034)) ([91a7327](https://github.com/magrhino/wudup/commit/91a7327eb1664e77008b6b1de93d43b2b06acb5f))
* **deps:** update docker:29.10.2-cli docker digest to cc8dfc3 ([#1049](https://github.com/magrhino/wudup/issues/1049)) ([7f2e121](https://github.com/magrhino/wudup/commit/7f2e121e1fa8b1153ccad76e92a348f6aae9e396))
* **python:** run the image and locked CI on Python 3.15 ([#1015](https://github.com/magrhino/wudup/issues/1015)) ([5eb4ba6](https://github.com/magrhino/wudup/commit/5eb4ba6b12fd5d2cf5b1563773a5d9c29d80e119))

## [0.69.0](https://github.com/magrhino/wudup/compare/v0.68.0...v0.69.0) (2026-12-03)


### Features

* **release-notes:** map packaging repos to upstream release notes ([#991](https://github.com/magrhino/wudup/issues/991)) ([d790f9e](https://github.com/magrhino/wudup/commit/d790f9e618279a6c34f7c5d46e199141dbd77011))
* **release-notes:** match GitHub releases by version when tag formats differ ([#989](https://github.com/magrhino/wudup/issues/989)) ([adeea98](https://github.com/magrhino/wudup/commit/adeea9890701b4d78a29036246144e96fc8729db))


### Bug Fixes

* **compose:** retry image pulls briefly when the registry rate-limits them ([#978](https://github.com/magrhino/wudup/issues/978)) ([b632fcd](https://github.com/magrhino/wudup/commit/b632fcda3ed130b3096d5d872c5ff6b7634ea165))
* **release-notes:** flag unnumbered CVE and vulnerability wording ([#977](https://github.com/magrhino/wudup/issues/977)) ([4807014](https://github.com/magrhino/wudup/commit/480701455a86eef8e4b7c01d4a609e65d86e5214))
* **webui:** unpin running apply-job panel so live log can scroll ([#966](https://github.com/magrhino/wudup/issues/966)) ([e2be899](https://github.com/magrhino/wudup/commit/e2be899136632e8c34a1748994bdb3d9cc6aa7fd))


### Dependencies

* **deps-dev:** bump jsdom from 30.1.3 to 31.0.1 in /webui ([#997](https://github.com/magrhino/wudup/issues/997)) ([e0d9abf](https://github.com/magrhino/wudup/commit/e0d9abfac4547d458793187e9c1aed874c59e209))
* **deps-dev:** bump the npm-development group across 1 directory with 3 updates ([#998](https://github.com/magrhino/wudup/issues/998)) ([e275e8e](https://github.com/magrhino/wudup/commit/e275e8e1d447e8650864cfbab26165c3149a5abd))
* **deps-dev:** bump the npm-development group across 1 directory with 7 updates ([#982](https://github.com/magrhino/wudup/issues/982)) ([ccd055d](https://github.com/magrhino/wudup/commit/ccd055d8418541ae4ce9495e8145fb45ea48e118))
* **deps-dev:** bump the python-development group across 1 directory with 5 updates ([#1003](https://github.com/magrhino/wudup/issues/1003)) ([51f8246](https://github.com/magrhino/wudup/commit/51f8246271cb46a015278811ffff50cd8b4e95d5))
* **deps:** bump pydantic from 2.14.1 to 2.14.3 in the pydantic-runtime group across 1 directory ([#961](https://github.com/magrhino/wudup/issues/961)) ([7fee297](https://github.com/magrhino/wudup/commit/7fee297716a47307df0d544efebd7ad1bcbdd6a6))
* **deps:** bump pydantic from 2.14.3 to 2.14.4 in the pydantic-runtime group across 1 directory ([#992](https://github.com/magrhino/wudup/issues/992)) ([5f5d896](https://github.com/magrhino/wudup/commit/5f5d896f2ef3332324329ff59251fbd50d0434e8))
* **deps:** bump the github-actions group across 1 directory with 7 updates ([#999](https://github.com/magrhino/wudup/issues/999)) ([920e8cf](https://github.com/magrhino/wudup/commit/920e8cfb41b61f35b77921556a9d594c58a2f930))
* **deps:** bump the github-actions group with 4 updates ([#974](https://github.com/magrhino/wudup/issues/974)) ([8ffd94e](https://github.com/magrhino/wudup/commit/8ffd94e02e9de4816367706fef7d540afc682707))
* **deps:** bump the npm-production group in /webui with 3 updates ([#971](https://github.com/magrhino/wudup/issues/971)) ([0031afe](https://github.com/magrhino/wudup/commit/0031afe9d4ba735179f76c0f9da7243ecc367df5))
* **deps:** bump the npm-production group in /webui with 3 updates ([#981](https://github.com/magrhino/wudup/issues/981)) ([6d6ca3a](https://github.com/magrhino/wudup/commit/6d6ca3a1067924da910acc5961e1a8274e20d386))
* **deps:** bump the npm-production group in /webui with 4 updates ([#995](https://github.com/magrhino/wudup/issues/995)) ([3ba6ee4](https://github.com/magrhino/wudup/commit/3ba6ee44ba7a9bb895c364380830877562107931))
* **deps:** bump the python-production group with 2 updates ([#994](https://github.com/magrhino/wudup/issues/994)) ([4acfb55](https://github.com/magrhino/wudup/commit/4acfb55e2d2427da09c9f55377ae601505a65d80))
* **deps:** bump the python-production group with 3 updates ([#969](https://github.com/magrhino/wudup/issues/969)) ([931f93e](https://github.com/magrhino/wudup/commit/931f93e252423ca8aefdcc2bdba3a6a7f7efa1ea))
* **deps:** bump the python-production group with 4 updates ([#980](https://github.com/magrhino/wudup/issues/980)) ([360b57a](https://github.com/magrhino/wudup/commit/360b57aa90bf207a6c8682fbe9e56b8d6d3e27b2))
* **deps:** update docker docker tag to v29.10.1 ([#976](https://github.com/magrhino/wudup/issues/976)) ([5e2d6d1](https://github.com/magrhino/wudup/commit/5e2d6d1355fd09dc2460165dafc5c8ca5ee4f0c6))

## [0.68.0](https://github.com/magrhino/wudup/compare/v0.67.0...v0.68.0) (2026-11-10)


### Features

* **compose:** load wudup settings from .env via env_file ([#948](https://github.com/magrhino/wudup/issues/948)) ([bc43332](https://github.com/magrhino/wudup/commit/bc43332484375486e21095b25c123cd95eaccc56)), closes [#461](https://github.com/magrhino/wudup/issues/461)
* **compose:** share one WUD password secret between WUD and WUDup ([#951](https://github.com/magrhino/wudup/issues/951)) ([3fb626a](https://github.com/magrhino/wudup/commit/3fb626a4c6ce5ea7b73c28c8e0ac2e8bf3d6906e))
* **onboarding:** check WUD API access and flag env setup in Doctor ([#950](https://github.com/magrhino/wudup/issues/950)) ([ac3fd89](https://github.com/magrhino/wudup/commit/ac3fd89c0f40e68d5a9ad83c36226e13ed21e82b))
* **web:** add read-only integrations API and token ([#958](https://github.com/magrhino/wudup/issues/958)) ([1a4e9df](https://github.com/magrhino/wudup/commit/1a4e9df9fbd424f0335c55db60296ea7d0b08b07))
* **webui:** block WUDup self-updates at plan review and selection ([#942](https://github.com/magrhino/wudup/issues/942)) ([5901c1d](https://github.com/magrhino/wudup/commit/5901c1de0efb55e88ef12b42174353bf20a44d2a))
* **webui:** skip a release until WUD offers a different one ([#938](https://github.com/magrhino/wudup/issues/938)) ([c25fb79](https://github.com/magrhino/wudup/commit/c25fb79ad25debaa3b995424cfb001cf90d49887))
* **webui:** snooze or skip a pending update from one row menu ([#940](https://github.com/magrhino/wudup/issues/940)) ([e0918d6](https://github.com/magrhino/wudup/commit/e0918d60059992efd8cea8a9a742aa9186463e8d))


### Bug Fixes

* **apply:** keep apply progress and verification accurate on partial failure ([#943](https://github.com/magrhino/wudup/issues/943)) ([0187b0f](https://github.com/magrhino/wudup/commit/0187b0f865aac26ee2286f6e6715d199462fd2d3))
* **security:** unblock edge image scans for CVE-2026-116587 ([#953](https://github.com/magrhino/wudup/issues/953)) ([9ed457c](https://github.com/magrhino/wudup/commit/9ed457ce7eff055162e69e36bc60c98955010a87))
* **security:** unblock image scans for x/net CVE-2026-78661 ([#960](https://github.com/magrhino/wudup/issues/960)) ([690e8c4](https://github.com/magrhino/wudup/commit/690e8c4a67d293685ee0461cf51da8f7f1e2bbf1))
* **self-update:** record Docker error detail when the image pull fails ([#945](https://github.com/magrhino/wudup/issues/945)) ([66639b5](https://github.com/magrhino/wudup/commit/66639b52ed3aaee743098af895ed6593eef81f78))


### Dependencies

* **deps-dev:** bump the python-development group across 1 directory with 5 updates ([#962](https://github.com/magrhino/wudup/issues/962)) ([a163f3f](https://github.com/magrhino/wudup/commit/a163f3fd658021f62adb834be27c81e2b2c97381))
* **deps:** bump @lucide/vue in /webui in the npm-production group ([#956](https://github.com/magrhino/wudup/issues/956)) ([7e61717](https://github.com/magrhino/wudup/commit/7e61717bfce143bd66317025b506ee0c1fe33cb2))
* **deps:** bump the github-actions group with 2 updates ([#965](https://github.com/magrhino/wudup/issues/965)) ([497cb83](https://github.com/magrhino/wudup/commit/497cb8307f04097b15165751507ff43e8c8671b3))
* **deps:** bump the github-actions group with 4 updates ([#957](https://github.com/magrhino/wudup/issues/957)) ([cca02cf](https://github.com/magrhino/wudup/commit/cca02cfbb55895f1aa26441c8830cb977da9140f))
* **deps:** bump the npm-production group in /webui with 2 updates ([#964](https://github.com/magrhino/wudup/issues/964)) ([e49375b](https://github.com/magrhino/wudup/commit/e49375bfb01673fa34b069c950947f39c4a7bd32))
* **deps:** bump the python-production group with 3 updates ([#963](https://github.com/magrhino/wudup/issues/963)) ([0cd871c](https://github.com/magrhino/wudup/commit/0cd871cc4d3815da009366b2137839f7a9a66b80))
* **deps:** bump the python-production group with 4 updates ([#954](https://github.com/magrhino/wudup/issues/954)) ([c8eff9d](https://github.com/magrhino/wudup/commit/c8eff9d076e8d12ea6f620d4a8463e420435b268))
* **make:** add test and lint wrappers for venv and PYTHONPATH ([#941](https://github.com/magrhino/wudup/issues/941)) ([ac46a02](https://github.com/magrhino/wudup/commit/ac46a027375d901734170f02f5d96a12cfb174df))

## [0.67.0](https://github.com/magrhino/wudup/compare/v0.66.0...v0.67.0) (2026-10-27)


### ⚠ BREAKING CHANGES

* **python:** running the wudup CLI outside the container now requires Python 3.11 or newer.

### Features

* **webui:** show sidebar counts for pending updates and containers ([#922](https://github.com/magrhino/wudup/issues/922)) ([8b7e32b](https://github.com/magrhino/wudup/commit/8b7e32b7ce8b89efa83499b055249f3070a0ec4a))
* **webui:** show stack restart impact in the plan review services list ([#902](https://github.com/magrhino/wudup/issues/902)) ([a429358](https://github.com/magrhino/wudup/commit/a42935863592acf05a13aa829835d2524b890d44))


### Bug Fixes

* **ci:** ignore cancelled duplicate CI runs in the dependency auto-merge gate ([#900](https://github.com/magrhino/wudup/issues/900)) ([f814d35](https://github.com/magrhino/wudup/commit/f814d35d869c144cc08ab9a66356787a5b799c6d))
* **digest:** accept containerd image-store image IDs when verifying pulls ([#908](https://github.com/magrhino/wudup/issues/908)) ([7cc99ff](https://github.com/magrhino/wudup/commit/7cc99ff8ca59ea025fce79f28372b8b9e34b86c7))
* **digest:** confirm index-backed tags instead of reporting them as moved ([#907](https://github.com/magrhino/wudup/issues/907)) ([2eff733](https://github.com/magrhino/wudup/commit/2eff733a6c7c41911eefa35000b2d909d4f02a34))
* **release-notes:** explain a rejected GITHUB_TOKEN instead of storing raw HTTP 401 ([#903](https://github.com/magrhino/wudup/issues/903)) ([82f2932](https://github.com/magrhino/wudup/commit/82f2932e9f5687dc4decba9b1d645cc906c9365c))
* **security:** unblock edge image scans for CVE-2026-111943 ([#919](https://github.com/magrhino/wudup/issues/919)) ([fa18bac](https://github.com/magrhino/wudup/commit/fa18bac82e276598193d03417e35192a21505e5a))
* **updater:** keep orphans when removal would take WUDup or its Docker endpoint ([#936](https://github.com/magrhino/wudup/issues/936)) ([3c226c6](https://github.com/magrhino/wudup/commit/3c226c6cfa5fe6a88ad56a0be9ebb0cdd9d1a1a2))


### Dependencies

* **deps-dev:** bump certifi from 2026.7.22 to 2026.10.19 ([#901](https://github.com/magrhino/wudup/issues/901)) ([e348eab](https://github.com/magrhino/wudup/commit/e348eab9a90b4b21d628e7d1c1ff3bcac250cbea))
* **deps-dev:** bump the npm-development group across 1 directory with 3 updates ([#931](https://github.com/magrhino/wudup/issues/931)) ([b73390c](https://github.com/magrhino/wudup/commit/b73390c2a67f22566ad8df8c5e2a4b9c734817bf))
* **deps-dev:** bump the npm-development group across 1 directory with 6 updates ([#906](https://github.com/magrhino/wudup/issues/906)) ([8138a77](https://github.com/magrhino/wudup/commit/8138a777fb5f51c6cfb60c36188294f1ae9592e3))
* **deps-dev:** bump the python-development group across 1 directory with 2 updates ([#896](https://github.com/magrhino/wudup/issues/896)) ([1447f97](https://github.com/magrhino/wudup/commit/1447f9705d3611c365fb2ba0a904675da37513de))
* **deps-dev:** bump the python-development group across 1 directory with 2 updates ([#927](https://github.com/magrhino/wudup/issues/927)) ([ef7ba35](https://github.com/magrhino/wudup/commit/ef7ba35bae11e994d8845cf603c205488fbcf1fe))
* **deps:** bump @lucide/vue in /webui in the npm-production group ([#929](https://github.com/magrhino/wudup/issues/929)) ([69b79d0](https://github.com/magrhino/wudup/commit/69b79d0ec4e42f1df088c9472230701fdb1ccd6a))
* **deps:** bump pydantic from 2.13.5 to 2.14.1 in the pydantic-runtime group across 1 directory ([#894](https://github.com/magrhino/wudup/issues/894)) ([baa8476](https://github.com/magrhino/wudup/commit/baa8476fd8cf43e71822adfe0259818f070f7f83))
* **deps:** bump setuptools from 84.0.0 to 84.1.0 ([#928](https://github.com/magrhino/wudup/issues/928)) ([e7a7359](https://github.com/magrhino/wudup/commit/e7a73599d9b2c40a5932fbff42224327eb9f4b20))
* **deps:** bump the github-actions group across 1 directory with 4 updates ([#899](https://github.com/magrhino/wudup/issues/899)) ([588757f](https://github.com/magrhino/wudup/commit/588757fea6faedeb8e6c9f72b3839dc8f66dba3c))
* **deps:** bump the github-actions group with 5 updates ([#932](https://github.com/magrhino/wudup/issues/932)) ([15da874](https://github.com/magrhino/wudup/commit/15da874da148a5a0c38f696967eea0a473702aec))
* **deps:** bump the npm-production group across 1 directory with 4 updates ([#905](https://github.com/magrhino/wudup/issues/905)) ([7994f9b](https://github.com/magrhino/wudup/commit/7994f9bc5b42696fde561eb1a38020a409d1807f))
* **deps:** bump the npm-production group in /webui with 2 updates ([#915](https://github.com/magrhino/wudup/issues/915)) ([37544f8](https://github.com/magrhino/wudup/commit/37544f8c9510b17fb84becc210ab187ef4efc716))
* **deps:** bump the python-production group across 1 directory with 2 updates ([#916](https://github.com/magrhino/wudup/issues/916)) ([cda1a50](https://github.com/magrhino/wudup/commit/cda1a50da04a27e14172b5976962bdec8bf9c2ba))
* **deps:** bump the python-production group with 2 updates ([#926](https://github.com/magrhino/wudup/issues/926)) ([bfd7a89](https://github.com/magrhino/wudup/commit/bfd7a89fce65d36a78c7a3dce9a504b561810eb9))
* **python:** require Python 3.11 now that 3.10 is end of life ([#909](https://github.com/magrhino/wudup/issues/909)) ([3aab1c1](https://github.com/magrhino/wudup/commit/3aab1c1137e1718780419397fb08d2ec3825ba04))

## [0.66.0](https://github.com/magrhino/wudup/compare/v0.65.2...v0.66.0) (2026-10-19)


### ⚠ BREAKING CHANGES

* **wudup:** POST /api/v1/pending/cleanup, /api/v1/pending/removal-plan and /api/v1/pending/removal are removed, and plan responses no longer include cleanup.cleanup_id or cleanup.can_remove_unmatched.
* **wudup:** POST /api/v1/pending/cleanup, /api/v1/pending/removal-plan and /api/v1/pending/removal are removed, and plan responses no longer include cleanup.cleanup_id or cleanup.can_remove_unmatched.
* **wudup:** the `updates`, `sync-wud-scripts`, and `truenas-status-export` container commands, `wudup updates`, `wudup init --profile host`, bin/updates, install.sh, the WUD shell scripts, and TrueNAS status checks are removed. The legacy-file-mode tag marks the last release (v0.65.2) that shipped them.

### refactor

* **wudup:** make the WUD API the WebUI's only pending source ([#826](https://github.com/magrhino/wudup/issues/826)) ([0c0bf55](https://github.com/magrhino/wudup/commit/0c0bf552ecd2b734868f803e9810281aab1c8979))
* **wudup:** remove shell callbacks, script sync, host CLI, and TrueNAS status ([#822](https://github.com/magrhino/wudup/issues/822)) ([3bd758d](https://github.com/magrhino/wudup/commit/3bd758d772a3e190251a2d45b3418ee94861bbf0))
* **wudup:** remove WebUI pending cleanup and removal actions ([#825](https://github.com/magrhino/wudup/issues/825)) ([b76b871](https://github.com/magrhino/wudup/commit/b76b8710aca12c188836c90ff8d753175147e8a1))


### Features

* **edge:** delete edge images older than the newest 50 builds ([#848](https://github.com/magrhino/wudup/issues/848)) ([85f05c1](https://github.com/magrhino/wudup/commit/85f05c1f4bffb5149ca15b73d530b1189a06e8df)), closes [#844](https://github.com/magrhino/wudup/issues/844)
* **release:** publish an edge image channel from main ([#843](https://github.com/magrhino/wudup/issues/843)) ([f64d490](https://github.com/magrhino/wudup/commit/f64d490ba1e12d90991a63a723d50d6c4af42b8a))
* **webui:** show only decision-relevant lines in pending plan review ([#859](https://github.com/magrhino/wudup/issues/859)) ([b12e4ca](https://github.com/magrhino/wudup/commit/b12e4caf167b87a04bde9241a5ab7f9dfec050e5))


### Bug Fixes

* **compose:** order stack services deterministically so plans stay stable ([#885](https://github.com/magrhino/wudup/issues/885)) ([b7e3d62](https://github.com/magrhino/wudup/commit/b7e3d62459e7e756d03206c4a8b4d1247778da4e))
* **compose:** refuse duplicate labels and keep comments on digest unpin ([#837](https://github.com/magrhino/wudup/issues/837)) ([9e8fb14](https://github.com/magrhino/wudup/commit/9e8fb1437206db584aa8798af533f9e715ee8cac))
* **compose:** sync Compose rewrites and remove updater backups ([#838](https://github.com/magrhino/wudup/issues/838)) ([0ea0f37](https://github.com/magrhino/wudup/commit/0ea0f374fc7b73721856bcc440903047b78b7534))
* **db:** make schema migrations all-or-nothing ([#866](https://github.com/magrhino/wudup/issues/866)) ([6f01bb7](https://github.com/magrhino/wudup/commit/6f01bb739ce4ca3e15de691cc43b12da1a6132d0))
* **maintainability:** keep --policy-file inside the --repo directory ([#886](https://github.com/magrhino/wudup/issues/886)) ([f6201db](https://github.com/magrhino/wudup/commit/f6201db3436ba30f8f5c0bc4369e5db8cd3f9750))
* **release:** publish each stable release's images once ([#849](https://github.com/magrhino/wudup/issues/849)) ([dd617df](https://github.com/magrhino/wudup/commit/dd617df3fe1208853ebed973f4e82385acb58a95))
* **retag:** block retags that would stop WUDup or its Docker endpoint ([#889](https://github.com/magrhino/wudup/issues/889)) ([2a61857](https://github.com/magrhino/wudup/commit/2a61857b0c75dd14e38609118c24e6b9625fc136)), closes [#887](https://github.com/magrhino/wudup/issues/887)
* **retag:** check approved Compose hash and keep stopped services stopped on rollback ([#835](https://github.com/magrhino/wudup/issues/835)) ([5e4cfc9](https://github.com/magrhino/wudup/commit/5e4cfc9d3f8fb10bf55b8a9ae38e383feee1a093))
* **security:** patch open dependency, CodeQL, and Scorecard alerts ([#830](https://github.com/magrhino/wudup/issues/830)) ([c9a65fd](https://github.com/magrhino/wudup/commit/c9a65fdba651b9699fcf08a7020b3ac0225179a1))
* **security:** unblock image scans and catch new CVEs daily ([#860](https://github.com/magrhino/wudup/issues/860)) ([ef133f1](https://github.com/magrhino/wudup/commit/ef133f1f0d80c1c8a197e7191e9f0734d1aea514))
* **tag-streams:** let suffixed tracking rules follow version part-count changes ([#884](https://github.com/magrhino/wudup/issues/884)) ([067d9fa](https://github.com/magrhino/wudup/commit/067d9fab18dd9e63da2f1bc6c853ff833c17bb86))
* terminate interrupted streaming commands ([#869](https://github.com/magrhino/wudup/issues/869)) ([82c2b74](https://github.com/magrhino/wudup/commit/82c2b740df5709ae5f4b7bc7e67410b37de7f145))
* **updater:** block updates that would stop WUDup's Docker endpoint ([#888](https://github.com/magrhino/wudup/issues/888)) ([f59014f](https://github.com/magrhino/wudup/commit/f59014f7f14cb0267fca4bc4b314df1f8baebb28))
* **updater:** clean up Compose, WUD entries and audit when a run is interrupted ([#872](https://github.com/magrhino/wudup/issues/872)) ([4937323](https://github.com/magrhino/wudup/commit/4937323310dae7fd4b728dae89432a70ecbafe37))
* **updater:** fail health gate when a selected service has no container ([#836](https://github.com/magrhino/wudup/issues/836)) ([cef9b6d](https://github.com/magrhino/wudup/commit/cef9b6df8d4f70b7b736ece1cf774e6bab40db7a))
* **updater:** keep tag exclusions from breaking variables or starting services ([#839](https://github.com/magrhino/wudup/issues/839)) ([3d7013f](https://github.com/magrhino/wudup/commit/3d7013fcadf268f7778af5078bfee84de0685431))
* **updater:** recognize published-port and network_mode Docker endpoints ([#890](https://github.com/magrhino/wudup/issues/890)) ([734fee8](https://github.com/magrhino/wudup/commit/734fee81c93ac4a751094f77c7df351c5319a715))
* **updater:** recreate or start containers on retry after a failed recreate ([#841](https://github.com/magrhino/wudup/issues/841)) ([b5156ab](https://github.com/magrhino/wudup/commit/b5156ab3134daa715ebc23d5d4346e4812f5da1f))
* **updater:** refuse to recreate override-file Compose projects ([#840](https://github.com/magrhino/wudup/issues/840)) ([a72a705](https://github.com/magrhino/wudup/commit/a72a705c3ecd312217a909d426b74caababfe0c1))
* **web-scheduler:** hold blocked auto-update slots and record missed runs ([#870](https://github.com/magrhino/wudup/issues/870)) ([6414152](https://github.com/magrhino/wudup/commit/6414152efc573586eded637b6c7ba29e6e899085))
* **webui:** correct documentation links ([#865](https://github.com/magrhino/wudup/issues/865)) ([05c42ed](https://github.com/magrhino/wudup/commit/05c42eddfe4d86f6ce92dfffae3ed85dbd6b6360))
* **webui:** drop duplicate image change and unscanned security noise from plan review ([#863](https://github.com/magrhino/wudup/issues/863)) ([8c5a69b](https://github.com/magrhino/wudup/commit/8c5a69bd8fb7231fcc21abe238990f1a8aebeb19))
* **webui:** explain stale plan rejections and offer a rebuild ([#883](https://github.com/magrhino/wudup/issues/883)) ([27846bc](https://github.com/magrhino/wudup/commit/27846bcbd6c4d1a18b9288269642c234df59b1db))
* **webui:** keep WUD API credentials off redirects and redact webhook errors ([#833](https://github.com/magrhino/wudup/issues/833)) ([96cb759](https://github.com/magrhino/wudup/commit/96cb759695f91c7e6c93216bedd39429a3f966b2))
* **webui:** prefer proxy X-Forwarded-* headers and keep /readyz local ([#831](https://github.com/magrhino/wudup/issues/831)) ([7f6f036](https://github.com/magrhino/wudup/commit/7f6f036ce1f9dfc37c39f0a24fa2cb73ef397616))
* **webui:** reserve login attempts and throttle bearer token guesses ([#832](https://github.com/magrhino/wudup/issues/832)) ([d11adf0](https://github.com/magrhino/wudup/commit/d11adf076a10cd422047213ab0c24163669b38f8))
* **webui:** reserve the mutation gate for container restarts ([#834](https://github.com/magrhino/wudup/issues/834)) ([43bfdf4](https://github.com/magrhino/wudup/commit/43bfdf40ca5bba53d729c850c6624b9f693666da))


### Performance Improvements

* **web:** time WebUI requests and stop repeating Docker reads per request ([#845](https://github.com/magrhino/wudup/issues/845)) ([0a2158d](https://github.com/magrhino/wudup/commit/0a2158dc40710273d9423f2a7b7e2efa1215a801))


### Dependencies

* **deps-dev:** bump the npm-development group across 1 directory with 2 updates ([#877](https://github.com/magrhino/wudup/issues/877)) ([87b417b](https://github.com/magrhino/wudup/commit/87b417b92523ca4e763fd1eda88202d92a9becb4))
* **deps-dev:** bump the npm-development group across 1 directory with 6 updates ([#862](https://github.com/magrhino/wudup/issues/862)) ([fd22796](https://github.com/magrhino/wudup/commit/fd227966503f10eaf12ad204c976193d16ae1e6c))
* **deps-dev:** bump the python-development group across 1 directory with 2 updates ([#852](https://github.com/magrhino/wudup/issues/852)) ([5913ff5](https://github.com/magrhino/wudup/commit/5913ff56e7c266b5e1d496ffc77c3d943de8d1f2))
* **deps-dev:** bump the python-development group across 1 directory with 2 updates ([#879](https://github.com/magrhino/wudup/issues/879)) ([7d16719](https://github.com/magrhino/wudup/commit/7d167190270e6daded66541e98ab4f1349be4c94))
* **deps:** bump @lucide/vue ([#853](https://github.com/magrhino/wudup/issues/853)) ([7670d6e](https://github.com/magrhino/wudup/commit/7670d6e7a7602adac110385768601a9e0c80e24a))
* **deps:** bump @vueuse/core from 14.4.0 to 15.0.0 in /webui ([#855](https://github.com/magrhino/wudup/issues/855)) ([99cca59](https://github.com/magrhino/wudup/commit/99cca59a6dc7f8384a03f505ffd07ca878eadee9))
* **deps:** bump source-map-js from 1.2.1 to 1.2.2 in /webui ([#857](https://github.com/magrhino/wudup/issues/857)) ([c86ab68](https://github.com/magrhino/wudup/commit/c86ab6821fa336d2bc61693a1d57b77bd8e085a5))
* **deps:** bump the github-actions group across 1 directory with 2 updates ([#880](https://github.com/magrhino/wudup/issues/880)) ([4630c30](https://github.com/magrhino/wudup/commit/4630c309bc5de1eef2ed61ac4b075ee7d09a1078))
* **deps:** bump the github-actions group across 1 directory with 3 updates ([#856](https://github.com/magrhino/wudup/issues/856)) ([3d603e6](https://github.com/magrhino/wudup/commit/3d603e613276e02d518cedd28cfb54f29814837b))
* **deps:** bump the npm-production group in /webui with 2 updates ([#875](https://github.com/magrhino/wudup/issues/875)) ([4ca3f6b](https://github.com/magrhino/wudup/commit/4ca3f6bf3ca86f3a5d47fad8de7b36dca79df992))
* **deps:** bump the python-production group with 2 updates ([#851](https://github.com/magrhino/wudup/issues/851)) ([6977030](https://github.com/magrhino/wudup/commit/6977030c384f9c951cbb059be375390691ba2a9c))
* **deps:** bump the python-production group with 2 updates ([#873](https://github.com/magrhino/wudup/issues/873)) ([56a1bb9](https://github.com/magrhino/wudup/commit/56a1bb970e4e5310c2d824e08f048cc15102514d))
* **deps:** bump the python-production group with 2 updates ([#895](https://github.com/magrhino/wudup/issues/895)) ([caf9f02](https://github.com/magrhino/wudup/commit/caf9f0217114cb21d4532ba7fb86d33b7d1eb9f9))
* **deps:** update aquasec/trivy docker tag to v0.75.0 ([#847](https://github.com/magrhino/wudup/issues/847)) ([388bc41](https://github.com/magrhino/wudup/commit/388bc415d6fd589aba2f85436ded62dcdf8e86de))

## [0.65.2](https://github.com/magrhino/wudup/compare/v0.65.1...v0.65.2) (2026-10-01)


### Bug Fixes

* **updater:** track release line after digest unpin ([#797](https://github.com/magrhino/wudup/issues/797)) ([c520684](https://github.com/magrhino/wudup/commit/c5206847e16298eb005406bf4c0f18b042417cfb))
* **webui:** suggest tracking filters for date-release tags ([#794](https://github.com/magrhino/wudup/issues/794)) ([152a96e](https://github.com/magrhino/wudup/commit/152a96e750f13624306f8302128836968a42f3cb))

## [0.65.1](https://github.com/magrhino/wudup/compare/v0.65.0...v0.65.1) (2026-09-30)


### Bug Fixes

* **webui:** add wud.tag.transform for four-part version tracking ([#792](https://github.com/magrhino/wudup/issues/792)) ([a3cb2cd](https://github.com/magrhino/wudup/commit/a3cb2cdc03eb8bfddbf3f71358767b339b5643b5))

## [0.65.0](https://github.com/magrhino/wudup/compare/v0.64.0...v0.65.0) (2026-09-28)


### Features

* **webui:** surface candidate scan action and trim pending queue rows ([#787](https://github.com/magrhino/wudup/issues/787)) ([85624c9](https://github.com/magrhino/wudup/commit/85624c964d96f3bae2db8c8df2b585ff9d8da4e5))


### Bug Fixes

* **webui:** drop tag rewrite count from stack headers ([#789](https://github.com/magrhino/wudup/issues/789)) ([f9787ad](https://github.com/magrhino/wudup/commit/f9787ad01971e15b10bb5dc88acfee663ccd99a6))
* **webui:** flag LinuxServer.io build downgrades ([#788](https://github.com/magrhino/wudup/issues/788)) ([53a29a4](https://github.com/magrhino/wudup/commit/53a29a45f3e47e5dc57df2884e63633a470c32de))
* **webui:** flag version downgrades and drop per-row scan disclaimer ([#778](https://github.com/magrhino/wudup/issues/778)) ([3b85be7](https://github.com/magrhino/wudup/commit/3b85be774be40c9c857662bfb6b709678e530afb))
* **webui:** hide matched release label and name upstream notes version ([#779](https://github.com/magrhino/wudup/issues/779)) ([b249a0a](https://github.com/magrhino/wudup/commit/b249a0a4e51c33efee9fe8c3a4bb8e3d6ddc6fc8))


### Dependencies

* **deps-dev:** bump ruff ([#782](https://github.com/magrhino/wudup/issues/782)) ([1916222](https://github.com/magrhino/wudup/commit/1916222a72e5b1c9c5f2dc6f4bb6f3501a6af806))
* **deps-dev:** bump the npm-development group across 1 directory with 4 updates ([#786](https://github.com/magrhino/wudup/issues/786)) ([f2a7b28](https://github.com/magrhino/wudup/commit/f2a7b28d6b07b2d2881eb87b93f1d4e8f808b40c))
* **deps:** bump idna from 3.19 to 3.20 in the python-production group ([#781](https://github.com/magrhino/wudup/issues/781)) ([a85dc4c](https://github.com/magrhino/wudup/commit/a85dc4cd7b658368d0bb468abc27a1646e307707))
* **deps:** bump the github-actions group across 1 directory with 6 updates ([#784](https://github.com/magrhino/wudup/issues/784)) ([cd557cc](https://github.com/magrhino/wudup/commit/cd557cc9de6b8b2ee5a742e55351d503107cdacb))

## [0.64.0](https://github.com/magrhino/wudup/compare/v0.63.0...v0.64.0) (2026-09-27)


### Features

* **webui:** render release notes markdown safely ([#757](https://github.com/magrhino/wudup/issues/757)) ([14d4f05](https://github.com/magrhino/wudup/commit/14d4f05cabab5936f3b1831d95262226b9d0077e))


### Bug Fixes

* **release:** apply always-update at the manifest level ([#777](https://github.com/magrhino/wudup/issues/777)) ([eab6d08](https://github.com/magrhino/wudup/commit/eab6d088cb07687e4e392bc99706b2a1c4c78054))
* **retags:** reconcile known-image records after late apply rollback ([#765](https://github.com/magrhino/wudup/issues/765)) ([5615a1b](https://github.com/magrhino/wudup/commit/5615a1bd70b27b1e1c7ce97d6e0b839fe3bdbd81)), closes [#742](https://github.com/magrhino/wudup/issues/742)
* **webui:** bound retained completed apply jobs ([#766](https://github.com/magrhino/wudup/issues/766)) ([d577cdc](https://github.com/magrhino/wudup/commit/d577cdc95c164569eb8ac0ccbdbcff729bc53a89))


### Dependencies

* **deps:** bump the npm-production group across 1 directory with 2 updates ([#759](https://github.com/magrhino/wudup/issues/759)) ([6d17377](https://github.com/magrhino/wudup/commit/6d173779a083fd2aaa8291686865df896418631a))
* **deps:** bump vitest to 5 and pydantic to 2.13.5 ([#761](https://github.com/magrhino/wudup/issues/761)) ([e3333e9](https://github.com/magrhino/wudup/commit/e3333e953c2dc878af665cd0fc83b862223807b2))

## [0.63.0](https://github.com/magrhino/wudup/compare/v0.62.0...v0.63.0) (2026-09-25)


### Features

* **webui:** clarify queue evidence and mobile hierarchy ([#753](https://github.com/magrhino/wudup/issues/753)) ([978d89e](https://github.com/magrhino/wudup/commit/978d89e24063131a479c7e6029cb81ca1b8bef44))
* **webui:** clarify update review and result summaries ([#751](https://github.com/magrhino/wudup/issues/751)) ([9a8dfd0](https://github.com/magrhino/wudup/commit/9a8dfd016c05cac69907a7be878d9ccc17592402))
* **webui:** complete pending update review summaries ([#752](https://github.com/magrhino/wudup/issues/752)) ([f127e07](https://github.com/magrhino/wudup/commit/f127e07cbcd6c0ed08c3355745c67ec46f97b3b4))
* **webui:** prioritize dashboard update decisions ([#754](https://github.com/magrhino/wudup/issues/754)) ([8481010](https://github.com/magrhino/wudup/commit/84810104b2ebc7196fcd3163d763c8932bff7860))


### Bug Fixes

* **webui:** clarify live tracking tag feedback ([#748](https://github.com/magrhino/wudup/issues/748)) ([bc2d751](https://github.com/magrhino/wudup/commit/bc2d7515eda1b989e46ce856896e046661ccce83))

## [0.62.0](https://github.com/magrhino/wudup/compare/v0.61.3...v0.62.0) (2026-09-23)


### Features

* **webui:** improve mobile container tracking repair ([#746](https://github.com/magrhino/wudup/issues/746)) ([66b9242](https://github.com/magrhino/wudup/commit/66b92424f206ea59cdf54300475f294604a488ae))

## [0.61.3](https://github.com/magrhino/wudup/compare/v0.61.2...v0.61.3) (2026-09-23)


### Bug Fixes

* **webui:** clarify tracking repair diff labels ([#744](https://github.com/magrhino/wudup/issues/744)) ([bb6e26f](https://github.com/magrhino/wudup/commit/bb6e26f0fb15c32519e7e8db87b0b0c8e2f22aae))

## [0.61.2](https://github.com/magrhino/wudup/compare/v0.61.1...v0.61.2) (2026-09-23)


### Bug Fixes

* **tracking:** preserve Alpine majors and clarify filter examples ([#740](https://github.com/magrhino/wudup/issues/740)) ([9e81a91](https://github.com/magrhino/wudup/commit/9e81a91d8cabc5500081160970b3ab1621d7c840))

## [0.61.1](https://github.com/magrhino/wudup/compare/v0.61.0...v0.61.1) (2026-09-22)


### Bug Fixes

* **release:** clear image security gate ([#718](https://github.com/magrhino/wudup/issues/718)) ([fa4d5e5](https://github.com/magrhino/wudup/commit/fa4d5e580dc882c8c5c714cc2176fabd32f2e90a))

## [0.61.0](https://github.com/magrhino/wudup/compare/v0.60.2...v0.61.0) (2026-09-22)


### Features

* **webui:** add tracked containers and tracking repair ([#717](https://github.com/magrhino/wudup/issues/717)) ([34c2fbf](https://github.com/magrhino/wudup/commit/34c2fbf88db0810b0021dce6f9abdaf35f786d99))


### Dependencies

* **deps-dev:** bump ruff ([#709](https://github.com/magrhino/wudup/issues/709)) ([73374ef](https://github.com/magrhino/wudup/commit/73374ef6686d5f25453cb62eea50026f8f768290))
* **deps:** bump the github-actions group with 5 updates ([#714](https://github.com/magrhino/wudup/issues/714)) ([def1967](https://github.com/magrhino/wudup/commit/def1967e46f37276303988b516988b5ff852c655))
* **deps:** bump the python-production group with 2 updates ([#708](https://github.com/magrhino/wudup/issues/708)) ([f536556](https://github.com/magrhino/wudup/commit/f536556ee3d17d43908bfd99bbd6c9ba01290f04))

## [0.60.2](https://github.com/magrhino/wudup/compare/v0.60.1...v0.60.2) (2026-09-20)


### Bug Fixes

* **retags:** prevent stale preview results and submissions ([#693](https://github.com/magrhino/wudup/issues/693)) ([beb9d91](https://github.com/magrhino/wudup/commit/beb9d91c1f843f581411cc252a47c2de2b07642c))


### Dependencies

* **deps:** upgrade pip to 26.2.1 ([#689](https://github.com/magrhino/wudup/issues/689)) ([9a2adb0](https://github.com/magrhino/wudup/commit/9a2adb003d972c89f8a870cdc7ea1dc4e3e72617))

## [0.60.1](https://github.com/magrhino/wudup/compare/v0.60.0...v0.60.1) (2026-09-17)


### Bug Fixes

* **webui:** accept IPv4 and IPv6 connections by default ([#685](https://github.com/magrhino/wudup/issues/685)) ([aca71bb](https://github.com/magrhino/wudup/commit/aca71bba5be7b7fda1c0f6d57c1d6f83d80fb088))

## [0.60.0](https://github.com/magrhino/wudup/compare/v0.59.10...v0.60.0) (2026-09-16)


### Features

* **webui:** clarify the update review flow ([#682](https://github.com/magrhino/wudup/issues/682)) ([8f23295](https://github.com/magrhino/wudup/commit/8f23295d9223cb7dc4a8478e91d851a4d565b78e))
* **webui:** promote candidate release information ([#683](https://github.com/magrhino/wudup/issues/683)) ([588cc40](https://github.com/magrhino/wudup/commit/588cc406a3543a8bdf2665a02e5727f75b3a0e24))


### Bug Fixes

* **webui:** clarify warning lifecycle and update recovery ([#681](https://github.com/magrhino/wudup/issues/681)) ([f91e922](https://github.com/magrhino/wudup/commit/f91e9223c1ac7261e39bd0891e4e9472069a0c5e))
* **webui:** restore changelog loading and recovery ([#680](https://github.com/magrhino/wudup/issues/680)) ([b16ef44](https://github.com/magrhino/wudup/commit/b16ef44c36fe0408ffb3a9a9b17cb79a8a915d9f))
* **webui:** streamline pending update review on mobile ([#684](https://github.com/magrhino/wudup/issues/684)) ([3a1d883](https://github.com/magrhino/wudup/commit/3a1d8831f042d9ef20f555fd284bdf4435463d8b))
* **wud:** support image-only release notes for socket-proxy ([#678](https://github.com/magrhino/wudup/issues/678)) ([ec632da](https://github.com/magrhino/wudup/commit/ec632da4b4d8e178d228a15c946c243f90a0d0e2))

## [0.59.10](https://github.com/magrhino/wudup/compare/v0.59.9...v0.59.10) (2026-09-15)


### Bug Fixes

* **webui:** prevent apply jobs from stopping wudup ([#670](https://github.com/magrhino/wudup/issues/670)) ([8716562](https://github.com/magrhino/wudup/commit/871656213d2507e8c2e6fd16d83c768c123bbe5c))

## [0.59.9](https://github.com/magrhino/wudup/compare/v0.59.8...v0.59.9) (2026-09-14)


### Bug Fixes

* **updater:** isolate preflight failures and clarify update results ([#668](https://github.com/magrhino/wudup/issues/668)) ([13483bd](https://github.com/magrhino/wudup/commit/13483bd988b5f38f47157d25b98eab83febe0d64))

## [0.59.8](https://github.com/magrhino/wudup/compare/v0.59.7...v0.59.8) (2026-09-14)


### Bug Fixes

* **db:** repair database directory permissions on startup ([#667](https://github.com/magrhino/wudup/issues/667)) ([83c1ab8](https://github.com/magrhino/wudup/commit/83c1ab82821ff76073bd42611ae9e85a914cf6be))


### Dependencies

* **deps-dev:** bump @playwright/test ([#665](https://github.com/magrhino/wudup/issues/665)) ([6c43c9c](https://github.com/magrhino/wudup/commit/6c43c9c918252024b071ff297df11f619f8772ee))
* **deps-dev:** bump ruff in the python-development group ([#661](https://github.com/magrhino/wudup/issues/661)) ([21ad1a7](https://github.com/magrhino/wudup/commit/21ad1a71ccfb0b52759f54a44d655604a74fd9d9))
* **deps:** bump anyio in the python-production group ([#660](https://github.com/magrhino/wudup/issues/660)) ([c3f96b2](https://github.com/magrhino/wudup/commit/c3f96b2e7d5bc1a400adc7efbc1dba00c0ef66ff))
* **deps:** bump nanoid from 3.3.17 to 3.3.19 in /webui ([#663](https://github.com/magrhino/wudup/issues/663)) ([81e6264](https://github.com/magrhino/wudup/commit/81e62645ca104dd236883ba107549abd5a085378))
* **deps:** bump the github-actions group with 2 updates ([#666](https://github.com/magrhino/wudup/issues/666)) ([384b97b](https://github.com/magrhino/wudup/commit/384b97b17bd38a5fa814b1ba3dafac2563e77ed1))
* **deps:** bump the npm-production group in /webui with 2 updates ([#664](https://github.com/magrhino/wudup/issues/664)) ([fd53e0d](https://github.com/magrhino/wudup/commit/fd53e0d386d88e9f478d406c02c66af40d51464a))

## [0.59.7](https://github.com/magrhino/wudup/compare/v0.59.6...v0.59.7) (2026-09-13)


### Bug Fixes

* **ci:** validate container startup before releases ([#658](https://github.com/magrhino/wudup/issues/658)) ([2e8fe35](https://github.com/magrhino/wudup/commit/2e8fe35b4ba948b2541b6c935c65a9f1dcc4b195))

## [0.59.6](https://github.com/magrhino/wudup/compare/v0.59.5...v0.59.6) (2026-09-11)


### Bug Fixes

* **auth:** bind session issuance to verified credentials ([#656](https://github.com/magrhino/wudup/issues/656)) ([6a5f5cc](https://github.com/magrhino/wudup/commit/6a5f5cca26e8c4a57f31b354b688ae819a5fc71f))
* **compose:** prevent image replacement during recreation ([#643](https://github.com/magrhino/wudup/issues/643)) ([5de4f19](https://github.com/magrhino/wudup/commit/5de4f19269803526dad25d970a0a92da895c634c))
* **db:** enforce private sqlite storage and trusted owners ([#657](https://github.com/magrhino/wudup/issues/657)) ([354687b](https://github.com/magrhino/wudup/commit/354687bc1e9a76763233d189053f81cb5fa00949))
* **digest:** verify registry manifests before applying updates ([#645](https://github.com/magrhino/wudup/issues/645)) ([2f4a1f8](https://github.com/magrhino/wudup/commit/2f4a1f8147ad0e35ad5c4c84136dd89c84c952f0))
* **registry:** restrict authentication requests ([#653](https://github.com/magrhino/wudup/issues/653)) ([bb68851](https://github.com/magrhino/wudup/commit/bb68851ff8ed926ba660639df1ab33dd164d393d))
* **webui:** clarify failed WUD update checks ([#641](https://github.com/magrhino/wudup/issues/641)) ([24c3c97](https://github.com/magrhino/wudup/commit/24c3c97d21d14befd5c9bc5d7b67f2999d2602fd))
* **wud:** align degraded warning with source detail ([#655](https://github.com/magrhino/wudup/issues/655)) ([802432e](https://github.com/magrhino/wudup/commit/802432e2a9946a79c898519d7feb937a9c0f191d))


### Dependencies

* **deps-dev:** bump @vue/test-utils ([#651](https://github.com/magrhino/wudup/issues/651)) ([22146f3](https://github.com/magrhino/wudup/commit/22146f3c13415afe6449a30f2459c11503d79a5b))
* **deps-dev:** bump ruff in the python-development group ([#648](https://github.com/magrhino/wudup/issues/648)) ([090c858](https://github.com/magrhino/wudup/commit/090c85853109c5adea68ed2b9b86df21140ea09c))
* **deps:** bump argon2-cffi-bindings from 25.1.0 to 26.1.0 ([#649](https://github.com/magrhino/wudup/issues/649)) ([fc8f9a4](https://github.com/magrhino/wudup/commit/fc8f9a4d7955bbbc3516ebd177dc8c4f7631835b))
* **deps:** bump click in the python-production group ([#647](https://github.com/magrhino/wudup/issues/647)) ([f8d79d7](https://github.com/magrhino/wudup/commit/f8d79d78aa38970c29f5825273b3f6c3d57b65b3))
* **deps:** bump the github-actions group with 5 updates ([#652](https://github.com/magrhino/wudup/issues/652)) ([fc5c250](https://github.com/magrhino/wudup/commit/fc5c250fefc17da939926f6d033f8484e729f05f))
* **deps:** bump the npm-production group in /webui with 4 updates ([#650](https://github.com/magrhino/wudup/issues/650)) ([413965b](https://github.com/magrhino/wudup/commit/413965b00389c1c9f51f0fd86bdd1912340dd5f2))

## [0.59.5](https://github.com/magrhino/wudup/compare/v0.59.4...v0.59.5) (2026-09-06)


### Bug Fixes

* **wud:** run a full watch from the rescan button ([#639](https://github.com/magrhino/wudup/issues/639)) ([4ea60d1](https://github.com/magrhino/wudup/commit/4ea60d164851f7b6b4e2ec97d052ffe13046b24e))

## [0.59.4](https://github.com/magrhino/wudup/compare/v0.59.3...v0.59.4) (2026-09-02)


### Bug Fixes

* **retags:** repair conflicting resolved-tag markers ([#637](https://github.com/magrhino/wudup/issues/637)) ([3fe8a16](https://github.com/magrhino/wudup/commit/3fe8a165572f814aa4a51911bca73fb8f941cfb5))


### Dependencies

* **deps-dev:** bump ruff in the python-development group ([#627](https://github.com/magrhino/wudup/issues/627)) ([ecc9c9e](https://github.com/magrhino/wudup/commit/ecc9c9e7905816e3fa66e1c7449e1bf1c57875a6))
* **deps-dev:** bump ruff in the python-development group ([#632](https://github.com/magrhino/wudup/issues/632)) ([c7ac82a](https://github.com/magrhino/wudup/commit/c7ac82af4fa4db564092373a7f506de8ee1dc665))
* **deps-dev:** bump the npm-development group across 1 directory with 4 updates ([#635](https://github.com/magrhino/wudup/issues/635)) ([3c10086](https://github.com/magrhino/wudup/commit/3c10086cc7262baf4b1889ca839e137e2c77b5d5))
* **deps:** bump the github-actions group with 3 updates ([#636](https://github.com/magrhino/wudup/issues/636)) ([27b752e](https://github.com/magrhino/wudup/commit/27b752ebf41a333f2aca82ed4681000922bce2bb))
* **deps:** bump the github-actions group with 5 updates ([#630](https://github.com/magrhino/wudup/issues/630)) ([b2573d9](https://github.com/magrhino/wudup/commit/b2573d98a8373d16bc4ddcc5cd6e866ab7bde343))
* **deps:** bump the npm-production group in /webui with 2 updates ([#629](https://github.com/magrhino/wudup/issues/629)) ([cf1627d](https://github.com/magrhino/wudup/commit/cf1627db27245ad926def62139fdf5a9d11f63ec))
* **deps:** bump the npm-production group in /webui with 2 updates ([#633](https://github.com/magrhino/wudup/issues/633)) ([65c31c4](https://github.com/magrhino/wudup/commit/65c31c431965a8a1712bbbaaafc139d2b01f6729))
* **deps:** bump the python-production group with 2 updates ([#631](https://github.com/magrhino/wudup/issues/631)) ([8b351e4](https://github.com/magrhino/wudup/commit/8b351e444d0e7007115e2a34e95c1afdf2a0defc))
* **deps:** bump the python-production group with 3 updates ([#626](https://github.com/magrhino/wudup/issues/626)) ([1e13299](https://github.com/magrhino/wudup/commit/1e13299d4382dbaab614e7b8736fb7db558ab2c3))

## [0.59.3](https://github.com/magrhino/wudup/compare/v0.59.2...v0.59.3) (2026-08-19)


### Bug Fixes

* **wud:** prevent stale digest applies and harden rescans ([#624](https://github.com/magrhino/wudup/issues/624)) ([5e87d9a](https://github.com/magrhino/wudup/commit/5e87d9a2937fd1a1b48c3e685182d45fec0d80b0))

## [0.59.2](https://github.com/magrhino/wudup/compare/v0.59.1...v0.59.2) (2026-08-18)


### Bug Fixes

* **updater:** preserve stopped container state ([#623](https://github.com/magrhino/wudup/issues/623)) ([bd0c3f5](https://github.com/magrhino/wudup/commit/bd0c3f557b05db0233999bd0f74faa617d9811fa))


### Dependencies

* **deps-dev:** bump ruff in the python-development group ([#617](https://github.com/magrhino/wudup/issues/617)) ([43c9694](https://github.com/magrhino/wudup/commit/43c9694365b97be4cc281fe3ac575b90a235ba28))
* **deps-dev:** bump the npm-development group in /webui with 2 updates ([#621](https://github.com/magrhino/wudup/issues/621)) ([42983a3](https://github.com/magrhino/wudup/commit/42983a3227b1c69bb3963a16ec4029f88f21d9c0))
* **deps:** bump dorny/paths-filter in the github-actions group ([#622](https://github.com/magrhino/wudup/issues/622)) ([038af96](https://github.com/magrhino/wudup/commit/038af962b4e6702b01707bc18d30e9c614f65cf5))
* **deps:** bump the npm-production group in /webui with 2 updates ([#620](https://github.com/magrhino/wudup/issues/620)) ([44218ca](https://github.com/magrhino/wudup/commit/44218ca9aabdaf476a3219ec50691b827c798160))
* **deps:** bump the python-production group with 2 updates ([#616](https://github.com/magrhino/wudup/issues/616)) ([244cfd5](https://github.com/magrhino/wudup/commit/244cfd512218ca540b7ab42b1822ab6037681886))

## [0.59.1](https://github.com/magrhino/wudup/compare/v0.59.0...v0.59.1) (2026-08-14)


### Bug Fixes

* **settings:** harden responsive accessibility ([#614](https://github.com/magrhino/wudup/issues/614)) ([485e1ca](https://github.com/magrhino/wudup/commit/485e1ca8cdbb0cdead2be80d9f2232ba043346aa))
* **webui:** clarify degraded WUD notifications ([#613](https://github.com/magrhino/wudup/issues/613)) ([e509d58](https://github.com/magrhino/wudup/commit/e509d58661e81171990256d586c6ceb2811de360))

## [0.59.0](https://github.com/magrhino/wudup/compare/v0.58.1...v0.59.0) (2026-08-12)


### Features

* **release-notes:** prioritize verified security updates ([#609](https://github.com/magrhino/wudup/issues/609)) ([609c846](https://github.com/magrhino/wudup/commit/609c84621a5c69165edaaa493ee213f919cfb97f))


### Bug Fixes

* **ui:** clarify release notification summary mode ([#608](https://github.com/magrhino/wudup/issues/608)) ([f457598](https://github.com/magrhino/wudup/commit/f4575988c855415166c26320460ef3bc27a25002))

## [0.58.1](https://github.com/magrhino/wudup/compare/v0.58.0...v0.58.1) (2026-08-12)


### Dependencies

* **deps-dev:** bump jsdom in /webui in the npm-development group ([#600](https://github.com/magrhino/wudup/issues/600)) ([bae4252](https://github.com/magrhino/wudup/commit/bae4252aae84484c3eb3f0ec305fa9bbe41e3418))
* **deps-dev:** bump ruff to 0.16.1 ([64748cc](https://github.com/magrhino/wudup/commit/64748ccb4bcf4afdf5a044132ec1dc0a54347464))
* **deps:** bump cffi in the python-production group ([#601](https://github.com/magrhino/wudup/issues/601)) ([617701f](https://github.com/magrhino/wudup/commit/617701f87aa25929291e8ff422ee4b46ebbc07b0))
* **deps:** bump pinia from 3.0.4 to 4.0.2 in /webui ([#569](https://github.com/magrhino/wudup/issues/569)) ([754ad94](https://github.com/magrhino/wudup/commit/754ad9495db5c46404e780061431686587f8966c))
* **deps:** bump the github-actions group with 4 updates ([#603](https://github.com/magrhino/wudup/issues/603)) ([ee2cafd](https://github.com/magrhino/wudup/commit/ee2cafdbf1c78677cd4379a4e2e360fe30acd190))

## [0.58.0](https://github.com/magrhino/wudup/compare/v0.57.2...v0.58.0) (2026-08-11)


### Features

* **updater:** guard Docker update stream changes ([#593](https://github.com/magrhino/wudup/issues/593)) ([9788b4c](https://github.com/magrhino/wudup/commit/9788b4c4e2597215dd4b0056e599975dadc11ce1))

## [0.57.2](https://github.com/magrhino/wudup/compare/v0.57.1...v0.57.2) (2026-08-10)


### Bug Fixes

* **updates:** enforce WUD metadata freshness before apply ([#594](https://github.com/magrhino/wudup/issues/594)) ([5e518a2](https://github.com/magrhino/wudup/commit/5e518a2b5e815336c5c3920ff9b7029cad3385b7))
* **webui:** restore file-backed dev fixtures ([#595](https://github.com/magrhino/wudup/issues/595)) ([25eb209](https://github.com/magrhino/wudup/commit/25eb209c9d2224fbbb6ef6525b1142d978255def))
* **webui:** treat empty pending source as unset ([#597](https://github.com/magrhino/wudup/issues/597)) ([90715bf](https://github.com/magrhino/wudup/commit/90715bff6f3622e60afeff09678fb4116bb19904))

## [0.57.1](https://github.com/magrhino/wudup/compare/v0.57.0...v0.57.1) (2026-08-09)


### Bug Fixes

* **retags:** clarify stale target errors ([#585](https://github.com/magrhino/wudup/issues/585)) ([f83e017](https://github.com/magrhino/wudup/commit/f83e017c097f5bad6ff0e6150584551878ae1279))
* **retags:** default retags to selected tags ([#587](https://github.com/magrhino/wudup/issues/587)) ([2fe37ec](https://github.com/magrhino/wudup/commit/2fe37ec5adb751101fe854fcb73caf5974098ed8))

## [0.57.0](https://github.com/magrhino/wudup/compare/v0.56.8...v0.57.0) (2026-08-07)


### Features

* **diagnostics:** add WUD pending issue dump ([#583](https://github.com/magrhino/wudup/issues/583)) ([f4ca103](https://github.com/magrhino/wudup/commit/f4ca1038898f70be44e872af24f13eba0c61ca0c))

## [0.56.8](https://github.com/magrhino/wudup/compare/v0.56.7...v0.56.8) (2026-08-05)


### Bug Fixes

* **wud:** heal api-backed pending state after updates ([#577](https://github.com/magrhino/wudup/issues/577)) ([8f745c4](https://github.com/magrhino/wudup/commit/8f745c4d796c2fb8c449d47c9469b59276dda0e3))

## [0.56.7](https://github.com/magrhino/wudup/compare/v0.56.6...v0.56.7) (2026-08-05)


### Bug Fixes

* **web:** recover degraded pending metadata safely ([#564](https://github.com/magrhino/wudup/issues/564)) ([dd68f14](https://github.com/magrhino/wudup/commit/dd68f14d0ca08ec9693f181961cb7c4de67223b5))

## [0.56.6](https://github.com/magrhino/wudup/compare/v0.56.5...v0.56.6) (2026-07-30)


### Bug Fixes

* **web:** scope WUD updates by compose stack ([#562](https://github.com/magrhino/wudup/issues/562)) ([d4ba4bc](https://github.com/magrhino/wudup/commit/d4ba4bc0251575feff6d196ebcc4402834cf99b6))

## [0.56.5](https://github.com/magrhino/wudup/compare/v0.56.4...v0.56.5) (2026-07-29)


### Bug Fixes

* **web:** preserve WUD pending observations across restarts ([#560](https://github.com/magrhino/wudup/issues/560)) ([71bfe6a](https://github.com/magrhino/wudup/commit/71bfe6ac129b8aac35d76d57776df713e8d37dea))

## [0.56.4](https://github.com/magrhino/wudup/compare/v0.56.3...v0.56.4) (2026-07-27)


### Bug Fixes

* **ci:** harden on-demand Node tooling ([#546](https://github.com/magrhino/wudup/issues/546)) ([b24885a](https://github.com/magrhino/wudup/commit/b24885acf69b10f7303379f4a4a05703384d72c9))
* **web:** preserve pending updates across WUD scan errors ([#553](https://github.com/magrhino/wudup/issues/553)) ([98e6ca5](https://github.com/magrhino/wudup/commit/98e6ca5e178acaf8b2e11588202e446c565ab930))

## [0.56.3](https://github.com/magrhino/wudup/compare/v0.56.2...v0.56.3) (2026-07-21)


### Bug Fixes

* **release-notes:** trust LSIO image releases ([#539](https://github.com/magrhino/wudup/issues/539)) ([ab9374f](https://github.com/magrhino/wudup/commit/ab9374f31e01d1dcfc72dc21ed9c3a4846a02355))
* **web:** refresh WUD snapshot on pending loads ([#537](https://github.com/magrhino/wudup/issues/537)) ([46e3356](https://github.com/magrhino/wudup/commit/46e3356f99286ad942db40e5b545b472500a120f))

## [0.56.2](https://github.com/magrhino/wudup/compare/v0.56.1...v0.56.2) (2026-07-14)


### Bug Fixes

* **retags:** prioritize safe running compose candidates ([#535](https://github.com/magrhino/wudup/issues/535)) ([7311ec3](https://github.com/magrhino/wudup/commit/7311ec38690b4a87ed0fb149292fe8ae620e80a5))

## [0.56.1](https://github.com/magrhino/wudup/compare/v0.56.0...v0.56.1) (2026-07-13)


### Bug Fixes

* **security-scans:** preserve target identity and verify image freshness ([#524](https://github.com/magrhino/wudup/issues/524)) ([651ee55](https://github.com/magrhino/wudup/commit/651ee551bc05841a98455fbed93ea6af57bf672e))


### Performance Improvements

* **retags:** reduce preview and apply latency ([#530](https://github.com/magrhino/wudup/issues/530)) ([3b31b65](https://github.com/magrhino/wudup/commit/3b31b65cc9e5163f92ecffaee0de29cbb5124211))

## [0.56.0](https://github.com/magrhino/wudup/compare/v0.55.1...v0.56.0) (2026-07-12)


### Features

* **webui:** prepare API-first public beta ([#519](https://github.com/magrhino/wudup/issues/519)) ([2cd7649](https://github.com/magrhino/wudup/commit/2cd76494064e9488d243a6b0a3f6838076f56290))


### Bug Fixes

* **notifications:** clarify release note digests ([#523](https://github.com/magrhino/wudup/issues/523)) ([f8f6039](https://github.com/magrhino/wudup/commit/f8f6039b4a148a41c865026b39ad13b2db5e0cde))

## [0.55.1](https://github.com/magrhino/wudup/compare/v0.55.0...v0.55.1) (2026-07-10)


### Bug Fixes

* **webui:** improve responsive accessibility and hierarchy ([#517](https://github.com/magrhino/wudup/issues/517)) ([4ddef0e](https://github.com/magrhino/wudup/commit/4ddef0e20d816ffd3577ec8dbb1c256a2d19bc5c))

## [0.55.0](https://github.com/magrhino/wudup/compare/v0.54.0...v0.55.0) (2026-07-10)


### Features

* **rollback:** add verified run rollback plans ([#516](https://github.com/magrhino/wudup/issues/516)) ([59311de](https://github.com/magrhino/wudup/commit/59311decfd10bf3d4cfafb3051397454c51bf19e))


### Bug Fixes

* **webui:** keep static demo apply paths read-only ([#504](https://github.com/magrhino/wudup/issues/504)) ([73934cb](https://github.com/magrhino/wudup/commit/73934cb0d01ca15cfc1e503c2d29969c878eb123))

## [0.54.0](https://github.com/magrhino/wudup/compare/v0.53.3...v0.54.0) (2026-07-10)


### Features

* **notifications:** add categorized discord digests ([#513](https://github.com/magrhino/wudup/issues/513)) ([10d378d](https://github.com/magrhino/wudup/commit/10d378d3b6f9ff48e7ec74682adaacde303a350b))


### Bug Fixes

* **pending:** show api-hidden snoozed update candidates ([#512](https://github.com/magrhino/wudup/issues/512)) ([04c9f53](https://github.com/magrhino/wudup/commit/04c9f53cbe3a160162d773b1f9f301e29f32e99c))
* **release-notes:** check LSIO upstream map drift ([#509](https://github.com/magrhino/wudup/issues/509)) ([d750f71](https://github.com/magrhino/wudup/commit/d750f7188b5fb53c6e60132c96eb967063a5e2cc))
* **release-notes:** fill missing LSIO upstream mappings ([#511](https://github.com/magrhino/wudup/issues/511)) ([55c9295](https://github.com/magrhino/wudup/commit/55c9295163f1dff9dca0054b87893fa2ff96f88b))

## [0.53.3](https://github.com/magrhino/wudup/compare/v0.53.2...v0.53.3) (2026-07-08)


### Bug Fixes

* **ui:** describe discord release notification titles ([#505](https://github.com/magrhino/wudup/issues/505)) ([3dc3ba8](https://github.com/magrhino/wudup/commit/3dc3ba83bdad1585b28a1e526530d3c14598f935))

## [0.53.2](https://github.com/magrhino/wudup/compare/v0.53.1...v0.53.2) (2026-07-06)


### Bug Fixes

* **release-notes:** prefer LSIO remote changes for upstream version ([#500](https://github.com/magrhino/wudup/issues/500)) ([13259f1](https://github.com/magrhino/wudup/commit/13259f1a6bb7ac1cda843d10fb5d091e0e423897))
* **web:** preserve WUD pending refresh state ([#498](https://github.com/magrhino/wudup/issues/498)) ([83f0267](https://github.com/magrhino/wudup/commit/83f02673ca212adecd720161ad16ef434d3a0cac))

## [0.53.1](https://github.com/magrhino/wudup/compare/v0.53.0...v0.53.1) (2026-07-05)


### Bug Fixes

* **release-notes:** clarify LSIO release notification repos ([#488](https://github.com/magrhino/wudup/issues/488)) ([278d117](https://github.com/magrhino/wudup/commit/278d11702fbdd7b9e31737ecdc392731a7af8831))
* **release-notes:** classify LSIO update changes ([#486](https://github.com/magrhino/wudup/issues/486)) ([736a64f](https://github.com/magrhino/wudup/commit/736a64f8fd6c2fe1d40ade5e04c1e891fcf1d283))

## [0.53.0](https://github.com/magrhino/wudup/compare/v0.52.5...v0.53.0) (2026-07-03)


### Features

* **security:** Compare installed and candidate security scans ([#484](https://github.com/magrhino/wudup/issues/484)) ([b170787](https://github.com/magrhino/wudup/commit/b170787eb9cd0a8d542f219a1d72d33650dcfda7))

## [0.52.5](https://github.com/magrhino/wudup/compare/v0.52.4...v0.52.5) (2026-07-03)


### Bug Fixes

* **security:** preserve registry identity for scan subjects ([#482](https://github.com/magrhino/wudup/issues/482)) ([7a7faa1](https://github.com/magrhino/wudup/commit/7a7faa1adddaf2c34e03d39c80285e0a5b5cda27))
* **self-update:** preserve trivy self-update image variant ([#480](https://github.com/magrhino/wudup/issues/480)) ([fca066f](https://github.com/magrhino/wudup/commit/fca066fe48b09c847c02db6f98abb57476f20bf4))


### Reverts

* **db:** remove accidental database test commit ([3567874](https://github.com/magrhino/wudup/commit/356787401e90ca0620dc5c92339943090bc6ce68))

## [0.52.4](https://github.com/magrhino/wudup/compare/v0.52.3...v0.52.4) (2026-07-02)


### Bug Fixes

* **demo:** simplify static demo fixtures ([#478](https://github.com/magrhino/wudup/issues/478)) ([2de0d11](https://github.com/magrhino/wudup/commit/2de0d11562e7160eae5c44ef4c72c48977d71efd))

## [0.52.3](https://github.com/magrhino/wudup/compare/v0.52.2...v0.52.3) (2026-07-02)


### Bug Fixes

* **digest:** fix digest handling ([#472](https://github.com/magrhino/wudup/issues/472)) ([f015409](https://github.com/magrhino/wudup/commit/f015409cc43e04175b7c1576e40fef4c46416404))

## [0.52.2](https://github.com/magrhino/wudup/compare/v0.52.1...v0.52.2) (2026-07-02)


### Bug Fixes

* **pending:** clarify pending multi-stack apply progress ([#470](https://github.com/magrhino/wudup/issues/470)) ([a55d358](https://github.com/magrhino/wudup/commit/a55d358dab8c0c0d4ff61bc7e20f928761c077e7))

## [0.52.1](https://github.com/magrhino/wudup/compare/v0.52.0...v0.52.1) (2026-07-02)


### Bug Fixes

* **api:** fix API pending state handling ([#469](https://github.com/magrhino/wudup/issues/469)) ([7a1c502](https://github.com/magrhino/wudup/commit/7a1c5025391e7639ecb56fc1d4daae6fef0ed39c))
* **ui:** refresh pending status after apply ([#467](https://github.com/magrhino/wudup/issues/467)) ([64827b2](https://github.com/magrhino/wudup/commit/64827b217737a2098863736164da6d52e9339b6b))

## [0.52.0](https://github.com/magrhino/wudup/compare/v0.51.0...v0.52.0) (2026-07-01)


### Features

* **api:** Make WUD API polling the default notification path ([#463](https://github.com/magrhino/wudup/issues/463)) ([ca95626](https://github.com/magrhino/wudup/commit/ca95626681d24103f9b2b5f01d7b02741a9086d3))
* **api:** refresh pending metadata without reloading queue state ([#465](https://github.com/magrhino/wudup/issues/465)) ([7b90736](https://github.com/magrhino/wudup/commit/7b907368982b08f56deaf32011f84c964e4fb64c))
* **notifications:** add notification delivery mode selector ([#466](https://github.com/magrhino/wudup/issues/466)) ([a979478](https://github.com/magrhino/wudup/commit/a979478207373a9a25b6db6fba6fe07830bf5ae3))


### Documentation

* refresh deployment docs ([#462](https://github.com/magrhino/wudup/issues/462)) ([53d19a6](https://github.com/magrhino/wudup/commit/53d19a65b29023be9f8d6e75954fee3f511bc0f4))

## [0.51.0](https://github.com/magrhino/wudup/compare/v0.50.0...v0.51.0) (2026-07-01)


### Features

* **wud:** add api-first update trigger ([#453](https://github.com/magrhino/wudup/issues/453)) ([9c4fa0d](https://github.com/magrhino/wudup/commit/9c4fa0dc7d9444590fed3b83e5fd29508812747b))

## [0.50.0](https://github.com/magrhino/wudup/compare/v0.49.1...v0.50.0) (2026-06-30)


### Features

* **notifications:** add webhook test action ([b84b84e](https://github.com/magrhino/wudup/commit/b84b84e57fb3820db44314b5df66906e70a9c5a2))


### Bug Fixes

* **release:** keep release pr current ([b092464](https://github.com/magrhino/wudup/commit/b0924641eb37ced17b69119dc8551454516b7f7b))
* **ui:** filter and paginate security scan findings ([#450](https://github.com/magrhino/wudup/issues/450)) ([76383cf](https://github.com/magrhino/wudup/commit/76383cff152676aafb770de4d31c67d3bbff7e2f))

## [0.49.1](https://github.com/magrhino/wudup/compare/v0.49.0...v0.49.1) (2026-06-30)


### Bug Fixes

* **ui:** add release notification settings ([#447](https://github.com/magrhino/wudup/issues/447)) ([5203984](https://github.com/magrhino/wudup/commit/52039848592690ddf87d39a77aef02e92ac5d997))

## [0.49.0](https://github.com/magrhino/wudup/compare/v0.48.1...v0.49.0) (2026-06-30)


### Features

* **release-notes:** add stateful notification dedupe ([#445](https://github.com/magrhino/wudup/issues/445)) ([3074cea](https://github.com/magrhino/wudup/commit/3074cea9250a544cc4cf3f2db125a388c3e4b1fc))


### Bug Fixes

* **ui:** Refine the Settings page layout and navigation map ([#442](https://github.com/magrhino/wudup/issues/442)) ([bc3a7b1](https://github.com/magrhino/wudup/commit/bc3a7b1d8782fbbabbf4ac9f31d091c7467047c8))

## [0.48.1](https://github.com/magrhino/wudup/compare/v0.48.0...v0.48.1) (2026-06-28)


### Bug Fixes

* **webui:** Show run metadata in the run detail view ([#432](https://github.com/magrhino/wudup/issues/432)) ([8755874](https://github.com/magrhino/wudup/commit/87558747526d93a22b1c75f212647c6d4a5ad297))

## [0.48.0](https://github.com/magrhino/wudup/compare/v0.47.0...v0.48.0) (2026-06-28)


### Features

* **security:** add opt-in scan backend ([#426](https://github.com/magrhino/wudup/issues/426)) ([dc5faae](https://github.com/magrhino/wudup/commit/dc5faaee3597939f2dc64e5f5c01ff2c63b40f55))
* **security:** resolve candidate scan subjects ([#424](https://github.com/magrhino/wudup/issues/424)) ([8c49f7e](https://github.com/magrhino/wudup/commit/8c49f7e9fb538c913954779ed14dfaa5b428757f))
* **webui:** surface security scan results and serialize refreshes ([#428](https://github.com/magrhino/wudup/issues/428)) ([f9d9e79](https://github.com/magrhino/wudup/commit/f9d9e791307f47846a8e64c40838eae33db3ad55))

## [0.47.0](https://github.com/magrhino/wudup/compare/v0.46.6...v0.47.0) (2026-06-28)


### Features

* **release-notes:** Add WebUI pending mutation flows and release notification support ([#422](https://github.com/magrhino/wudup/issues/422)) ([f3b1b73](https://github.com/magrhino/wudup/commit/f3b1b73697370b62fc551f71820ccaec281d6a86))
* **security:** add opt-in scan backend ([#426](https://github.com/magrhino/wudup/issues/426)) ([dc5faae](https://github.com/magrhino/wudup/commit/dc5faaee3597939f2dc64e5f5c01ff2c63b40f55))
* **security:** resolve candidate scan subjects ([#424](https://github.com/magrhino/wudup/issues/424)) ([8c49f7e](https://github.com/magrhino/wudup/commit/8c49f7e9fb538c913954779ed14dfaa5b428757f))
* **webui:** surface security scan results and serialize refreshes ([#428](https://github.com/magrhino/wudup/issues/428)) ([f9d9e79](https://github.com/magrhino/wudup/commit/f9d9e791307f47846a8e64c40838eae33db3ad55))


### Documentation

* **agents:** Add issue creation guidance to repo instructions ([#414](https://github.com/magrhino/wudup/issues/414)) ([83707a0](https://github.com/magrhino/wudup/commit/83707a0e30cb4c00adf385b74909307ab1227fc0))

## [0.46.6](https://github.com/magrhino/wudup/compare/v0.46.5...v0.46.6) (2026-06-25)


### Bug Fixes

* **retag:** Fix retag selection UX in WebUI and demo fixtures ([#409](https://github.com/magrhino/wudup/issues/409)) ([eab1b91](https://github.com/magrhino/wudup/commit/eab1b91fba80d602fb561d4e743fe3b20a42e599))

## [0.46.5](https://github.com/magrhino/wudup/compare/v0.46.4...v0.46.5) (2026-06-24)


### Bug Fixes

* **ui:** Add retag page release links and demo data support ([#407](https://github.com/magrhino/wudup/issues/407)) ([29997e1](https://github.com/magrhino/wudup/commit/29997e17301ea8cc6efc3e3c0557019c39a7b2f2))

## [0.46.4](https://github.com/magrhino/wudup/compare/v0.46.3...v0.46.4) (2026-06-24)


### Bug Fixes

* **webui:** Expand GitHub latest retag fallback to use LSIO release tags ([#404](https://github.com/magrhino/wudup/issues/404)) ([f93a1ee](https://github.com/magrhino/wudup/commit/f93a1eed8dc994e336d9160f3dbfadc40207704d))

## [0.46.3](https://github.com/magrhino/wudup/compare/v0.46.2...v0.46.3) (2026-06-23)


### Bug Fixes

* **release:** avoid blocking image smoke checks ([#402](https://github.com/magrhino/wudup/issues/402)) ([5ac33e5](https://github.com/magrhino/wudup/commit/5ac33e53d1e66490c95d66590ad2ae5a868d5b0c))

## [0.46.2](https://github.com/magrhino/wudup/compare/v0.46.1...v0.46.2) (2026-06-23)


### Bug Fixes

* apply job finalization after release-please failures ([#401](https://github.com/magrhino/wudup/issues/401)) ([ecce2ea](https://github.com/magrhino/wudup/commit/ecce2ea62882c5babb24adaefcf2898506b21cac))
* **docker:** Extend Docker E2E coverage for digest pinning and stack recreate mode ([#399](https://github.com/magrhino/wudup/issues/399)) ([902dfbc](https://github.com/magrhino/wudup/commit/902dfbc8f6a383357612ba318591d4861538363a))

## [0.46.1](https://github.com/magrhino/wudup/compare/v0.46.0...v0.46.1) (2026-06-23)


### Bug Fixes

* **proxy:** Allow hostname entries in trusted proxy configuration ([#396](https://github.com/magrhino/wudup/issues/396)) ([c76774d](https://github.com/magrhino/wudup/commit/c76774d6affe0bb45e215324b877ecb581b092e2))

## [0.46.0](https://github.com/magrhino/wudup/compare/v0.45.6...v0.46.0) (2026-06-22)


### Features

* **api:** add WUD API configuration diagnostics to Doctor ([#386](https://github.com/magrhino/wudup/issues/386)) ([1a62b4a](https://github.com/magrhino/wudup/commit/1a62b4ae298c47ca7d83f59a77280b9a5f9db6af))
* **web:** Add Authenticated WUD-API Support ([#395](https://github.com/magrhino/wudup/issues/395)) ([0fa4b6a](https://github.com/magrhino/wudup/commit/0fa4b6ac69ea2b445031b9bbdb0034711df1aee7))
* **webui:** Add pending plan review and WebUI state handling for scheduled updates ([#387](https://github.com/magrhino/wudup/issues/387)) ([f102399](https://github.com/magrhino/wudup/commit/f102399cc9f8921a7e25480381392f31c2ee910c))
* **webui:** Add pending selection support across WebUI and WUD API ([#388](https://github.com/magrhino/wudup/issues/388)) ([df7d7bb](https://github.com/magrhino/wudup/commit/df7d7bb7f19adac114c9a0e9c9bb1fd353c75800))


### Bug Fixes

* **api:** WUD API retry behavior after transient outages ([#384](https://github.com/magrhino/wudup/issues/384)) ([7a776da](https://github.com/magrhino/wudup/commit/7a776da81990101507333410f5af8d341645d8a6))

## [0.45.6](https://github.com/magrhino/wudup/compare/v0.45.5...v0.45.6) (2026-06-21)


### Bug Fixes

* **ci:** Danger workflow permissions for PR comments and status updates ([#383](https://github.com/magrhino/wudup/issues/383)) ([cf577c6](https://github.com/magrhino/wudup/commit/cf577c6ae143978f45bcbed71126d405b1f47b88))
* **container:** add default WebUI and readiness healthcheck ([#380](https://github.com/magrhino/wudup/issues/380)) ([9b5dacf](https://github.com/magrhino/wudup/commit/9b5dacf751acb065bce8d1c4f9d1df1e8091483a))
* **release:** Harden WebUI changelog tag parsing ([#379](https://github.com/magrhino/wudup/issues/379)) ([f1f8d86](https://github.com/magrhino/wudup/commit/f1f8d869783c835c0400be03d1a2c58b731e6165))

## [0.45.5](https://github.com/magrhino/wudup/compare/v0.45.4...v0.45.5) (2026-06-20)


### Bug Fixes

* **webui:** Wait for WUD API readiness during WebUI startup ([#370](https://github.com/magrhino/wudup/issues/370)) ([539879f](https://github.com/magrhino/wudup/commit/539879f16e3742c82d8133eb43057e85af471f96))

## [0.45.4](https://github.com/magrhino/wudup/compare/v0.45.3...v0.45.4) (2026-06-20)


### Bug Fixes

* **updates:** Default WUDup updates to run without sudo ([#368](https://github.com/magrhino/wudup/issues/368)) ([7e028ab](https://github.com/magrhino/wudup/commit/7e028abd026cdff5103262d9ec6b94a8795e1536))

## [0.45.3](https://github.com/magrhino/wudup/compare/v0.45.2...v0.45.3) (2026-06-20)


### Bug Fixes

* **ui:** centralize touch target and semantic color tokens ([ce9c25d](https://github.com/magrhino/wudup/commit/ce9c25db8783397051fdad62b7581d824f7faec0))
* **ui:** improve mobile action touch targets ([96f4abc](https://github.com/magrhino/wudup/commit/96f4abcace2ec11c4c8507fca3388f71ed5a6d47))
* **ui:** polish disclosure marker and focus radius ([2bdbaf0](https://github.com/magrhino/wudup/commit/2bdbaf05fe20544044af5517da5951b0413bf417))


### Documentation

* **webui:** document dark border token ([7e0016d](https://github.com/magrhino/wudup/commit/7e0016d485fcc4870a63200687a4665f1fb60163))

## [0.45.2](https://github.com/magrhino/WUD-Updater/compare/v0.45.1...v0.45.2) (2026-06-20)


### Bug Fixes

* **demo:** decouple static fixtures from release versions ([#363](https://github.com/magrhino/WUD-Updater/issues/363)) ([dc6af3b](https://github.com/magrhino/WUD-Updater/commit/dc6af3bd32c3f48375a3e90f0dc8a710fddba886))

## [0.45.1](https://github.com/magrhino/WUD-Updater/compare/v0.45.0...v0.45.1) (2026-06-20)


### Bug Fixes

* **notes:** fix release notes for digest-pinned refs ([#361](https://github.com/magrhino/WUD-Updater/issues/361)) ([be13e13](https://github.com/magrhino/WUD-Updater/commit/be13e13258ae7c0117e1cdb790efe5cf95a3cae2))

## [0.45.0](https://github.com/magrhino/WUD-Updater/compare/v0.44.0...v0.45.0) (2026-06-19)


### Features

* **web:** add static demo fixture catalog generator ([#356](https://github.com/magrhino/WUD-Updater/issues/356)) ([1fc2270](https://github.com/magrhino/WUD-Updater/commit/1fc2270fa1eae2799e350805b3c66f8e7f4726ac))

## [0.44.0](https://github.com/magrhino/WUD-Updater/compare/v0.43.0...v0.44.0) (2026-06-19)


### Features

* **retags:** add refreshed GitHub latest fallback previews ([#354](https://github.com/magrhino/WUD-Updater/issues/354)) ([9509fb9](https://github.com/magrhino/WUD-Updater/commit/9509fb9b8471d09c17d18b03e2a338dec57e47ae))


### Bug Fixes

* **ci:** [StepSecurity] Apply security best practices ([#352](https://github.com/magrhino/WUD-Updater/issues/352)) ([ee70781](https://github.com/magrhino/WUD-Updater/commit/ee7078186a74fd9b14e659c30756ded63e80e886))

## [0.43.0](https://github.com/magrhino/WUD-Updater/compare/v0.42.5...v0.43.0) (2026-06-18)


### Features

* **webui:** enable default WUD API discovery ([#350](https://github.com/magrhino/WUD-Updater/issues/350)) ([18129a6](https://github.com/magrhino/WUD-Updater/commit/18129a6affa08cbf5f373e87f660d59198d50899))


### Bug Fixes

* **tests:** Check Python dependency versions before running tests ([#349](https://github.com/magrhino/WUD-Updater/issues/349)) ([5a777a8](https://github.com/magrhino/WUD-Updater/commit/5a777a87ec08962dfca2239c247c37302ce7630a))

## [0.42.5](https://github.com/magrhino/WUD-Updater/compare/v0.42.4...v0.42.5) (2026-06-18)


### Bug Fixes

* **ui:** Unify snoozed pending selection handling in the WebUI ([#347](https://github.com/magrhino/WUD-Updater/issues/347)) ([28eee55](https://github.com/magrhino/WUD-Updater/commit/28eee55216d587b2a1fd7e281354097ea96ab55a))

## [0.42.4](https://github.com/magrhino/WUD-Updater/compare/v0.42.3...v0.42.4) (2026-06-18)


### Bug Fixes

* **webui:** Redesign the WebUI for a responsive layout ([#345](https://github.com/magrhino/WUD-Updater/issues/345)) ([527165e](https://github.com/magrhino/WUD-Updater/commit/527165e4725db83fa5e09e49701ec7f0c5aceb13))

## [0.42.3](https://github.com/magrhino/WUD-Updater/compare/v0.42.2...v0.42.3) (2026-06-18)


### Bug Fixes

* **scripts:** Release Please PRs in CodeRabbit reviews ([#339](https://github.com/magrhino/WUD-Updater/issues/339)) ([6c9fb93](https://github.com/magrhino/WUD-Updater/commit/6c9fb9360aaf4b83aa0cf229e5fcfedac65c3c9d))
* **webui:** fix app layout issues ([#341](https://github.com/magrhino/WUD-Updater/issues/341)) ([62a9315](https://github.com/magrhino/WUD-Updater/commit/62a93152626bc4229390343dddf25fc2ca7f57ae))
* **webui:** fix mobile sidebar focus scrolling and narrow-width layout ([#344](https://github.com/magrhino/WUD-Updater/issues/344)) ([ce6d1af](https://github.com/magrhino/WUD-Updater/commit/ce6d1af94ba00a357b143d3ea3be7deefd5826b2))

## [0.42.2](https://github.com/magrhino/WUD-Updater/compare/v0.42.1...v0.42.2) (2026-06-17)


### Bug Fixes

* **db:** refactor database migrations and sqlite timeout ([#335](https://github.com/magrhino/WUD-Updater/issues/335)) ([2dd8d88](https://github.com/magrhino/WUD-Updater/commit/2dd8d8852a2a8e5680a076595a0a0b8f224b176d))
* **scripts:** harden shell script failure handling ([#337](https://github.com/magrhino/WUD-Updater/issues/337)) ([ca9881b](https://github.com/magrhino/WUD-Updater/commit/ca9881b2c82ae8768fd7b92169a08cfd10868f09))

## [0.42.1](https://github.com/magrhino/WUD-Updater/compare/v0.42.0...v0.42.1) (2026-06-17)


### Bug Fixes

* **deps:** align Pydantic runtime pins ([c006bfb](https://github.com/magrhino/WUD-Updater/commit/c006bfb3895234df9afa1d6ab57bf3e753c1ffd3))

## [0.42.0](https://github.com/magrhino/WUD-Updater/compare/v0.41.0...v0.42.0) (2026-06-17)


### Features

* **ui:** pending search and selection state handling ([#332](https://github.com/magrhino/WUD-Updater/issues/332)) ([863a222](https://github.com/magrhino/WUD-Updater/commit/863a222861bb1db30bc242570e424deea6aad77f))

## [0.41.0](https://github.com/magrhino/WUD-Updater/compare/v0.40.0...v0.41.0) (2026-06-17)


### Features

* **first-run:** reduce WUD Compose configuration ([#330](https://github.com/magrhino/WUD-Updater/issues/330)) ([b20d400](https://github.com/magrhino/WUD-Updater/commit/b20d4006aeaf26188c8437ea76bf668fff9d1f26))

## [0.40.0](https://github.com/magrhino/WUD-Updater/compare/v0.39.0...v0.40.0) (2026-06-17)


### Features

* **snoozes:** Add dependency snooze support to the WebUI and backend ([#298](https://github.com/magrhino/WUD-Updater/issues/298)) ([f995092](https://github.com/magrhino/WUD-Updater/commit/f9950929858417916cfa789b0a7a992e96210d41))


### Bug Fixes

* **sonar:** SonarQube issues across updater and WebUI ([#326](https://github.com/magrhino/WUD-Updater/issues/326)) ([23b7788](https://github.com/magrhino/WUD-Updater/commit/23b77882391f481ff97b4b90df5c06e2ad553446))


### Documentation

* **webui:** prefer playwright plugin validation ([e80bd64](https://github.com/magrhino/WUD-Updater/commit/e80bd6440d25723e2bcc095a18fdb30e309463d3))

## [0.39.0](https://github.com/magrhino/WUD-Updater/compare/v0.38.4...v0.39.0) (2026-06-15)


### Features

* **retags:** Add Retags management support to the WebUI and backend ([#289](https://github.com/magrhino/WUD-Updater/issues/289)) ([60bea75](https://github.com/magrhino/WUD-Updater/commit/60bea75295822abc863cdfd077018423a0d304b8))
* **webui:** add post-update verification ([#287](https://github.com/magrhino/WUD-Updater/issues/287)) ([58abcce](https://github.com/magrhino/WUD-Updater/commit/58abccece8126cd551f9a6526726381463fb9a0f))

## [0.38.4](https://github.com/magrhino/WUD-Updater/compare/v0.38.3...v0.38.4) (2026-06-13)


### Bug Fixes

* **shell:** Fix shell portability and update path-aware Python tests ([#285](https://github.com/magrhino/WUD-Updater/issues/285)) ([f997b56](https://github.com/magrhino/WUD-Updater/commit/f997b5630945357ad69d74c7cfe5572797b0afb2))
* **updater:** Handle stale pending digest entries during WUD retries ([#284](https://github.com/magrhino/WUD-Updater/issues/284)) ([f525afb](https://github.com/magrhino/WUD-Updater/commit/f525afbfc7792e636f2620c2709d6b02897ede8f))
* **webui:** serialize run history digest provenance ([#282](https://github.com/magrhino/WUD-Updater/issues/282)) ([66a3add](https://github.com/magrhino/WUD-Updater/commit/66a3add7d2ff37280d04513be077014587e95bdd))

## [0.38.3](https://github.com/magrhino/WUD-Updater/compare/v0.38.2...v0.38.3) (2026-06-13)


### Bug Fixes

* **compose:** support digest unpin for multiline images ([#278](https://github.com/magrhino/WUD-Updater/issues/278)) ([f0979d2](https://github.com/magrhino/WUD-Updater/commit/f0979d28897f522adf8aef923e64fe44ff75c5be))

## [0.38.2](https://github.com/magrhino/WUD-Updater/compare/v0.38.1...v0.38.2) (2026-06-13)


### Bug Fixes

* **demo:** Refactor demo WebUI API into focused modules ([#273](https://github.com/magrhino/WUD-Updater/issues/273)) ([cbdfb4d](https://github.com/magrhino/WUD-Updater/commit/cbdfb4d462ec7677d62e55f47212f45275bbc856))
* **digest:** Persist digest tag provenance in SQLite and expose it through the WebUI ([#274](https://github.com/magrhino/WUD-Updater/issues/274)) ([ab4bf84](https://github.com/magrhino/WUD-Updater/commit/ab4bf84577b69c290bfb1e724e8a35e1a3e2673f))
* pending plan review and digest update flows ([#275](https://github.com/magrhino/WUD-Updater/issues/275)) ([795f972](https://github.com/magrhino/WUD-Updater/commit/795f9723bf8b87c83a5354c85fdc576e82a0730f))


### Documentation

* add vscode gitignore ([a8c17a7](https://github.com/magrhino/WUD-Updater/commit/a8c17a7ec8eec47217aac7e478bdd3f18e3e9642))

## [0.38.1](https://github.com/magrhino/WUD-Updater/compare/v0.38.0...v0.38.1) (2026-06-09)


### Bug Fixes

* **web:** remove facade monkeypatch seams ([#257](https://github.com/magrhino/WUD-Updater/issues/257)) ([c326990](https://github.com/magrhino/WUD-Updater/commit/c32699078507f1c0aa6114d18c205cea5d358862))


### Documentation

* Add demo link to Web Deployment section ([91b97ca](https://github.com/magrhino/WUD-Updater/commit/91b97caf126aadf274708e3d545b40f40f61776a))
* Add donation section to README ([59672f4](https://github.com/magrhino/WUD-Updater/commit/59672f4364b58e58b87ad90cda99dfe85a8e83e7))
* Fix header formatting in README.md ([fbdeab4](https://github.com/magrhino/WUD-Updater/commit/fbdeab4078f39844e27f6c04ffe526dc66b16bd8))
* guide agents toward composable backend modules ([#234](https://github.com/magrhino/WUD-Updater/issues/234)) ([c7c791e](https://github.com/magrhino/WUD-Updater/commit/c7c791e755b620f6b13e75d4e865d9d7cad3fcff))

## [0.38.0](https://github.com/magrhino/WUD-Updater/compare/v0.37.0...v0.38.0) (2026-06-07)


### Features

* Harden the updates wrapper and TrueNAS checks and Remove bash ([#217](https://github.com/magrhino/WUD-Updater/issues/217)) ([9550872](https://github.com/magrhino/WUD-Updater/commit/955087206482da482c13497b35fb5b0236e45d15))


### Bug Fixes

* [codex] harden digest-pin updates and CI maintenance ([#215](https://github.com/magrhino/WUD-Updater/issues/215)) ([bf47041](https://github.com/magrhino/WUD-Updater/commit/bf47041deb4ea0f6ae11c0206e1198e9e6c78db0))
* [codex] maintainability quick wins ([#216](https://github.com/magrhino/WUD-Updater/issues/216)) ([4a1bbee](https://github.com/magrhino/WUD-Updater/commit/4a1bbeeb4e0a01a7b007403e23335fd69e3aab93))
* **digest:** allow updater to read human tags and rewrite to regex ([#213](https://github.com/magrhino/WUD-Updater/issues/213)) ([c821414](https://github.com/magrhino/WUD-Updater/commit/c82141431301adc91cbd8aea227aec51335a6fb8))
* fix regression findings ([#229](https://github.com/magrhino/WUD-Updater/issues/229)) ([2c39377](https://github.com/magrhino/WUD-Updater/commit/2c39377002afcbd2543c90baa2de542f2f84f5eb))
* **tests:** run local full suite sections in parallel ([#211](https://github.com/magrhino/WUD-Updater/issues/211)) ([d48aae4](https://github.com/magrhino/WUD-Updater/commit/d48aae438f8f466300268d714e4093fa34d86490))

## [0.37.0](https://github.com/magrhino/WUD-Updater/compare/v0.36.1...v0.37.0) (2026-06-05)


### Features

* Support digest-pin rematching for tagged WUD entries ([#209](https://github.com/magrhino/WUD-Updater/issues/209)) ([d6fa1ad](https://github.com/magrhino/WUD-Updater/commit/d6fa1ad01c52f3248f8bea5d460d227473faba64))

## [0.36.1](https://github.com/magrhino/WUD-Updater/compare/v0.36.0...v0.36.1) (2026-06-05)


### Bug Fixes

* apply CodeRabbit auto-fixes ([87f84ba](https://github.com/magrhino/WUD-Updater/commit/87f84bad5cf91fc9a47784a4c8faf3e085f52932))
* Merge pull request [#205](https://github.com/magrhino/WUD-Updater/issues/205) from magrhino/codex/fix-webui-compose-ignore-default ([76922af](https://github.com/magrhino/WUD-Updater/commit/76922af3d07fdb738bffd7c0a303fd8729ef7c80))
* **webui:** clarify onboarding check diagnostics ([3068e85](https://github.com/magrhino/WUD-Updater/commit/3068e85d4660a3b2ae3757cc30ab1ea85e30b3ec))
* **webui:** preserve default compose ignores in doctor ([ea026bb](https://github.com/magrhino/WUD-Updater/commit/ea026bbd6f8695220753e7fa1d001e6ee6e03647))

## [0.36.0](https://github.com/magrhino/WUD-Updater/compare/v0.35.1...v0.36.0) (2026-06-05)


### Features

* **tests:** parallelize Python test suite with pytest-xdist ([dc16409](https://github.com/magrhino/WUD-Updater/commit/dc164096d24a4792da610fdf1bfd8794003158a8))
* **updater:** add digest-pin compose updates ([c0cc0dc](https://github.com/magrhino/WUD-Updater/commit/c0cc0dc27fb8e0096eb191203d38208ef3a23205))


### Bug Fixes

* apply CodeRabbit auto-fixes ([3a92885](https://github.com/magrhino/WUD-Updater/commit/3a928853f88ae44eb0cbb731618c966b14a0f674))
* apply CodeRabbit auto-fixes ([afc15a5](https://github.com/magrhino/WUD-Updater/commit/afc15a5f14721006681926781da65a7600c685a0))
* **digest:** reuse primary http resolver for index digest ([4348c5f](https://github.com/magrhino/WUD-Updater/commit/4348c5f6db14c714c0e6ab548a3cc402b3be0cb9))
* **updater:** reduce digest-pin verification false negatives ([e7b1005](https://github.com/magrhino/WUD-Updater/commit/e7b1005ee89bb94f34d688b1c4700caee7c189bf))
* **updater:** verify digest-pin self-update targets ([f203d68](https://github.com/magrhino/WUD-Updater/commit/f203d680a9b2a7e6a4b7497c8488732dc9711bc1))

## [0.35.1](https://github.com/magrhino/WUD-Updater/compare/v0.35.0...v0.35.1) (2026-06-05)


### Bug Fixes

* **webui:** pending update safety cues ([#197](https://github.com/magrhino/WUD-Updater/issues/197)) ([bb62b12](https://github.com/magrhino/WUD-Updater/commit/bb62b123128662197e76b8d6f415e5d177cefd0c))

## [0.35.0](https://github.com/magrhino/WUD-Updater/compare/v0.34.2...v0.35.0) (2026-06-04)


### Features

* **ui:** improve run history and audit log ([#195](https://github.com/magrhino/WUD-Updater/issues/195)) ([f6ad5e1](https://github.com/magrhino/WUD-Updater/commit/f6ad5e11536e9b6be360661bd7d8b43f225b106a))

## [0.34.2](https://github.com/magrhino/WUD-Updater/compare/v0.34.1...v0.34.2) (2026-06-04)


### Bug Fixes

* **webui:** Refine stale pending diagnostics in the WebUI ([#192](https://github.com/magrhino/WUD-Updater/issues/192)) ([8474f56](https://github.com/magrhino/WUD-Updater/commit/8474f5631aee1e59cd3171f49f8f4011b9bbef9f))

## [0.34.1](https://github.com/magrhino/WUD-Updater/compare/v0.34.0...v0.34.1) (2026-06-04)


### Bug Fixes

* **webui:** change default port to 7417 ([f099195](https://github.com/magrhino/WUD-Updater/commit/f09919568d4db6a48ddee674f1f836c528d88bec))


### Documentation

* Update and clarify docs to suggest webui is preferred deployment ([cc34c08](https://github.com/magrhino/WUD-Updater/commit/cc34c08db0d9f4ed70ff52330e8009ede23358a3))
* **webui:** clarify env examples for deployments ([7892792](https://github.com/magrhino/WUD-Updater/commit/7892792f8a8a8e50278daa0321ecf5d9113b594e))

## [0.34.0](https://github.com/magrhino/WUD-Updater/compare/v0.33.0...v0.34.0) (2026-06-04)


### Features

* **webui:** [codex] add apply preflight readiness summary ([#189](https://github.com/magrhino/WUD-Updater/issues/189)) ([1b180cc](https://github.com/magrhino/WUD-Updater/commit/1b180cc6d23b7429a9269dcebf1f7c2e13ec0fed))

## [0.33.0](https://github.com/magrhino/WUD-Updater/compare/v0.32.0...v0.33.0) (2026-06-03)


### Features

* **webui:** [codex] add WebUI self-update banner ([#184](https://github.com/magrhino/WUD-Updater/issues/184)) ([5e6b135](https://github.com/magrhino/WUD-Updater/commit/5e6b1354ae2294d757e4cd7b73c86ac223dcbc11))


### Documentation

* Add GNU General Public License v3 ([303fc72](https://github.com/magrhino/WUD-Updater/commit/303fc728e69c5df67c1fff209563d5203793005b))

## [0.32.0](https://github.com/magrhino/WUD-Updater/compare/v0.31.5...v0.32.0) (2026-06-03)


### Features

* **ui:** add diagnostics support bundle ([#182](https://github.com/magrhino/WUD-Updater/issues/182)) ([88408d5](https://github.com/magrhino/WUD-Updater/commit/88408d582886f5726f53ab823a0f6c84d74d0010))

## [0.31.5](https://github.com/magrhino/WUD-Updater/compare/v0.31.4...v0.31.5) (2026-06-02)


### Bug Fixes

* **ui:** harden static demo artifact tests ([28183c6](https://github.com/magrhino/WUD-Updater/commit/28183c67ef658d601a713a2c95809c81303adc5d))

## [0.31.4](https://github.com/magrhino/WUD-Updater/compare/v0.31.3...v0.31.4) (2026-06-02)


### Bug Fixes

* **verification:** Verify GHCR digests before applying WUD updates ([#174](https://github.com/magrhino/WUD-Updater/issues/174)) ([bab9707](https://github.com/magrhino/WUD-Updater/commit/bab97078512f5b45cc77e1a944e151566c0b2592))

## [0.31.3](https://github.com/magrhino/WUD-Updater/compare/v0.31.2...v0.31.3) (2026-06-01)


### Bug Fixes

* **webui:** clarify stack names on pending page ([4fa5fa8](https://github.com/magrhino/WUD-Updater/commit/4fa5fa83f16a6a3a76f57522e5170371ffa84737))
* **webui:** Collapse completed live logs behind a toggle ([#172](https://github.com/magrhino/WUD-Updater/issues/172)) ([98fe6ae](https://github.com/magrhino/WUD-Updater/commit/98fe6ae831045ea118b7b88fc42b258f1b940403))

## [0.31.2](https://github.com/magrhino/WUD-Updater/compare/v0.31.1...v0.31.2) (2026-06-01)


### Bug Fixes

* **ui:** improve login autofill handling ([9f37755](https://github.com/magrhino/WUD-Updater/commit/9f37755f4a947ad47277bd16408ac2f55d1a39a1))
* **webui:** Recover GitHub release links from running GHCR containers ([#159](https://github.com/magrhino/WUD-Updater/issues/159)) ([4de5ea7](https://github.com/magrhino/WUD-Updater/commit/4de5ea77b138fd4039ca62a9bb12bc8e388758be))

## [0.31.1](https://github.com/magrhino/WUD-Updater/compare/v0.31.0...v0.31.1) (2026-06-01)


### Bug Fixes

* **config:** honor updater and WebUI env defaults ([#154](https://github.com/magrhino/WUD-Updater/issues/154)) ([930380c](https://github.com/magrhino/WUD-Updater/commit/930380cc16b4c60788036a37ea646967b0af1d36))

## [0.31.0](https://github.com/magrhino/WUD-Updater/compare/v0.30.0...v0.31.0) (2026-06-01)


### Features

* **ui:** Add onboarding tour and relaunch controls to the WebUI ([#153](https://github.com/magrhino/WUD-Updater/issues/153)) ([b145167](https://github.com/magrhino/WUD-Updater/commit/b145167ff463b48e72f5a6718843941a404f497e))
* **ui:** Polish WebUI with clearer empty and completion states ([#150](https://github.com/magrhino/WUD-Updater/issues/150)) ([a49e1f2](https://github.com/magrhino/WUD-Updater/commit/a49e1f2883fc63a83a2a67384472308593ac7089))


### Bug Fixes

* **webui:** Add shared update-target helpers for management forms ([#152](https://github.com/magrhino/WUD-Updater/issues/152)) ([8461eea](https://github.com/magrhino/WUD-Updater/commit/8461eea806585fe9311372aabc9bbc67770c90b5))

## [0.30.0](https://github.com/magrhino/WUD-Updater/compare/v0.29.0...v0.30.0) (2026-05-31)


### Features

* **cli:** add init configuration wizard ([#147](https://github.com/magrhino/WUD-Updater/issues/147)) ([9e31e17](https://github.com/magrhino/WUD-Updater/commit/9e31e177fb56fa8c852f0762ea5fc930e52d2b3e))
* **webui:** add first-run onboarding checklist ([#145](https://github.com/magrhino/WUD-Updater/issues/145)) ([8743e21](https://github.com/magrhino/WUD-Updater/commit/8743e21dc13f10c4e2faee20f786ffcb6b5d2b58))
* **webui:** Add managed WebUI preferences to Settings ([#149](https://github.com/magrhino/WUD-Updater/issues/149)) ([8845c6e](https://github.com/magrhino/WUD-Updater/commit/8845c6eeb04b11f1900ecc1663106ea5db8776b8))
* **webui:** Add restart path setting to the WebUI ([#148](https://github.com/magrhino/WUD-Updater/issues/148)) ([2f1ec82](https://github.com/magrhino/WUD-Updater/commit/2f1ec823840a4c348861974657ec0bfdd0c49de7))

## [0.29.0](https://github.com/magrhino/WUD-Updater/compare/v0.28.0...v0.29.0) (2026-05-31)


### Features

* **webui:** add structured doctor results panel ([#142](https://github.com/magrhino/WUD-Updater/issues/142)) ([5404c35](https://github.com/magrhino/WUD-Updater/commit/5404c350693c88d162c334dc8c4336d1394a9f87))

## [0.28.0](https://github.com/magrhino/WUD-Updater/compare/v0.27.1...v0.28.0) (2026-05-31)


### Features

* **webui:** Polish the settings page for clearer runtime configuration ([#140](https://github.com/magrhino/WUD-Updater/issues/140)) ([550851c](https://github.com/magrhino/WUD-Updater/commit/550851c7c147a57ba8c266e6b323eca23110275a))


### Documentation

* **webui:** streamline compose env defaults ([285036b](https://github.com/magrhino/WUD-Updater/commit/285036bbd1d3eba5ea1b435cb5fe112221949c7a))

## [0.27.1](https://github.com/magrhino/WUD-Updater/compare/v0.27.0...v0.27.1) (2026-05-31)


### Bug Fixes

* **auth:** throttle failed webui logins ([#138](https://github.com/magrhino/WUD-Updater/issues/138)) ([405fee4](https://github.com/magrhino/WUD-Updater/commit/405fee47236b42fea501acf1d586ce8ae28a2229))

## [0.27.0](https://github.com/magrhino/WUD-Updater/compare/v0.26.0...v0.27.0) (2026-05-31)


### Features

* **webui:** Add selected pending-entry removal to the WebUI demo ([#135](https://github.com/magrhino/WUD-Updater/issues/135)) ([6bf9e11](https://github.com/magrhino/WUD-Updater/commit/6bf9e11ec1d19523abd934139d996c4e5f8bf709))

## [0.26.0](https://github.com/magrhino/WUD-Updater/compare/v0.25.0...v0.26.0) (2026-05-30)


### Features

* **ui:** add unmatched pending cleanup ([#133](https://github.com/magrhino/WUD-Updater/issues/133)) ([3747aea](https://github.com/magrhino/WUD-Updater/commit/3747aeab9c785fe9bc8fb164fbd37cee3518304d))

## [0.25.0](https://github.com/magrhino/WUD-Updater/compare/v0.24.2...v0.25.0) (2026-05-30)


### Features

* **webui:** Replace the sidebar mutation badge with a release link ([#130](https://github.com/magrhino/WUD-Updater/issues/130)) ([b43464a](https://github.com/magrhino/WUD-Updater/commit/b43464a0bc516358f5157c48ff318bca0727d06e))

## [0.24.2](https://github.com/magrhino/WUD-Updater/compare/v0.24.1...v0.24.2) (2026-05-30)


### Bug Fixes

* **ui:** Polish WebUI demo state and pending page interactions ([#127](https://github.com/magrhino/WUD-Updater/issues/127)) ([6c9a1a2](https://github.com/magrhino/WUD-Updater/commit/6c9a1a25010a2f069055c625f3642a9a1a5cf22e))

## [0.24.1](https://github.com/magrhino/WUD-Updater/compare/v0.24.0...v0.24.1) (2026-05-30)


### Bug Fixes

* **web:** Avoid resolving pending stack groups in status ([#123](https://github.com/magrhino/WUD-Updater/issues/123)) ([c963a55](https://github.com/magrhino/WUD-Updater/commit/c963a558d89a97644a40d0212de8a81ca3bbcea2))

## [0.24.0](https://github.com/magrhino/WUD-Updater/compare/v0.23.3...v0.24.0) (2026-05-30)


### Features

* **ui:** Add a system-aware theme toggle to the WebUI ([#121](https://github.com/magrhino/WUD-Updater/issues/121)) ([160af1f](https://github.com/magrhino/WUD-Updater/commit/160af1fcaad74bdc9f23203264331617d5449615))

## [0.23.3](https://github.com/magrhino/WUD-Updater/compare/v0.23.2...v0.23.3) (2026-05-29)


### Bug Fixes

* **release:** scope release lookup to repository ([d74e8f7](https://github.com/magrhino/WUD-Updater/commit/d74e8f7af29e44bf623fe5ed2ff956e8d9a37ca4))

## [0.23.2](https://github.com/magrhino/WUD-Updater/compare/v0.23.1...v0.23.2) (2026-05-29)


### Bug Fixes

* **release:** handle manifest release output fallback ([556c5f2](https://github.com/magrhino/WUD-Updater/commit/556c5f2f657fa2a5a933a7cd7afc7148f41aa63b))

## [0.23.1](https://github.com/magrhino/WUD-Updater/compare/v0.23.0...v0.23.1) (2026-05-29)


### Continuous Integration

* **release:** force 0.23.1 release check ([9f5ebc4](https://github.com/magrhino/WUD-Updater/commit/9f5ebc4b1216ee8552052a371502441277039f64))

## [0.23.0](https://github.com/magrhino/WUD-Updater/compare/v0.22.2...v0.23.0) (2026-05-29)


### Features

* **auth:** add WebUI admin recovery flow ([#109](https://github.com/magrhino/WUD-Updater/issues/109)) ([730e032](https://github.com/magrhino/WUD-Updater/commit/730e032ea73968cda23395c3d314de632e1949b6))
* **web:** add minimal unauthenticated health endpoint ([#108](https://github.com/magrhino/WUD-Updater/issues/108)) ([5be4e3a](https://github.com/magrhino/WUD-Updater/commit/5be4e3ab3094d5f3327fad46f8b8fe6106d2a4ac))

## [0.22.2](https://github.com/magrhino/WUD-Updater/compare/v0.22.1...v0.22.2) (2026-05-29)


### Bug Fixes

* **webui:** show recovery message for lost apply jobs ([#104](https://github.com/magrhino/WUD-Updater/issues/104)) ([584d111](https://github.com/magrhino/WUD-Updater/commit/584d1116261c7270fa72bcc862fc0b847cca4299))

## [0.22.1](https://github.com/magrhino/WUD-Updater/compare/v0.22.0...v0.22.1) (2026-05-29)


### Bug Fixes

* **webui:** explain unavailable release notes ([91dbb26](https://github.com/magrhino/WUD-Updater/commit/91dbb2641ea7583c271f6c1c989f9d96a51650f3))
* **webui:** resolve release notes from docker source labels ([6990546](https://github.com/magrhino/WUD-Updater/commit/6990546ca9a3770b232ff3798ea6d171c768c968))

## [0.22.0](https://github.com/magrhino/WUD-Updater/compare/v0.21.2...v0.22.0) (2026-05-29)


### Features

* **webui:** Preserve legacy Discord release-note payloads while adding a shared webui release-note helper ([#77](https://github.com/magrhino/WUD-Updater/issues/77)) ([5f2741c](https://github.com/magrhino/WUD-Updater/commit/5f2741c9d9d0300c9f60b3902490a4910a03e78d))

## [0.21.2](https://github.com/magrhino/WUD-Updater/compare/v0.21.1...v0.21.2) (2026-05-29)


### Bug Fixes

* **webui:** stabilize mobile shell accessibility ([#75](https://github.com/magrhino/WUD-Updater/issues/75)) ([d28638f](https://github.com/magrhino/WUD-Updater/commit/d28638f6ec05a02b9c993176f945043bef7f1f63))

## [0.21.1](https://github.com/magrhino/WUD-Updater/compare/v0.21.0...v0.21.1) (2026-05-29)


### Bug Fixes

* **webui:** Refine WebUI styling around shared Naive theme tokens ([#73](https://github.com/magrhino/WUD-Updater/issues/73)) ([6ba6122](https://github.com/magrhino/WUD-Updater/commit/6ba6122e3b81d7125f4ec3d80e350619d6ee8af6))

## [0.21.0](https://github.com/magrhino/WUD-Updater/compare/v0.20.1...v0.21.0) (2026-05-29)


### Features

* **ui:** improve pending update controls ([09f9ff1](https://github.com/magrhino/WUD-Updater/commit/09f9ff10f27c4747086a94f989d679625e28ca33))

## [0.20.1](https://github.com/magrhino/WUD-Updater/compare/v0.20.0...v0.20.1) (2026-05-29)


### Bug Fixes

* **ui:** Add parity pages for WebUI state management ([#69](https://github.com/magrhino/WUD-Updater/issues/69)) ([04373aa](https://github.com/magrhino/WUD-Updater/commit/04373aacc62b4d1c25f05afefed237ffafd68e73))

## [0.20.0](https://github.com/magrhino/WUD-Updater/compare/v0.19.0...v0.20.0) (2026-05-28)


### Features

* **webui:** Expose typed WebUI state operations ([#67](https://github.com/magrhino/WUD-Updater/issues/67)) ([3441090](https://github.com/magrhino/WUD-Updater/commit/34410908c4c15069e4c066317c12ff8ec9bb1346))

## [0.19.0](https://github.com/magrhino/WUD-Updater/compare/v0.18.0...v0.19.0) (2026-05-28)


### Features

* **webui:** Add safe WebUI plan application and container docs ([#64](https://github.com/magrhino/WUD-Updater/issues/64)) ([9b0fdff](https://github.com/magrhino/WUD-Updater/commit/9b0fdff3c2005c17279639d4008ed64a76ecaa81))

## [0.18.0](https://github.com/magrhino/WUD-Updater/compare/v0.17.0...v0.18.0) (2026-05-28)


### Features

* **ui:** Add local Vue dev server and seeded demo state ([#61](https://github.com/magrhino/WUD-Updater/issues/61)) ([d5b349d](https://github.com/magrhino/WUD-Updater/commit/d5b349d66f38d6a4ec0e867a575cb64cec380988))


### Bug Fixes

* **auth:** Add first-run setup and session-based login for the WebUI ([#63](https://github.com/magrhino/WUD-Updater/issues/63)) ([f40d0e9](https://github.com/magrhino/WUD-Updater/commit/f40d0e96d8b6fe820eaec1c0d01f88270205e12d))

## [0.17.0](https://github.com/magrhino/WUD-Updater/compare/v0.16.0...v0.17.0) (2026-05-28)


### Features

* **ui:** add read-only vue webui ([#58](https://github.com/magrhino/WUD-Updater/issues/58)) ([5d343c0](https://github.com/magrhino/WUD-Updater/commit/5d343c09d713787df5bf418e6965cadd5192edeb))

## [0.16.0](https://github.com/magrhino/WUD-Updater/compare/v0.15.1...v0.16.0) (2026-05-28)


### Features

* **web:** [codex] add read-only WebUI API foundation ([#56](https://github.com/magrhino/WUD-Updater/issues/56)) ([285dabe](https://github.com/magrhino/WUD-Updater/commit/285dabe414db8ff1cb022abd33ab2c6839dc52d6))

## [0.15.1](https://github.com/magrhino/WUD-Updater/compare/v0.15.0...v0.15.1) (2026-05-25)


### Bug Fixes

* **updater:** preflight invalid compose ports ([#55](https://github.com/magrhino/WUD-Updater/issues/55)) ([4b0c1dc](https://github.com/magrhino/WUD-Updater/commit/4b0c1dcc3d50fc445d16239a587edbe29d708f9f))
* **updates:** allow selectable tag exclusions ([#53](https://github.com/magrhino/WUD-Updater/issues/53)) ([49864ec](https://github.com/magrhino/WUD-Updater/commit/49864eca3602f73698202755c3e458b446f9189f))

## [0.15.0](https://github.com/magrhino/WUD-Updater/compare/v0.14.1...v0.15.0) (2026-05-25)


### Features

* **doctor:** Add container doctor mode for WUD-Updater ([#51](https://github.com/magrhino/WUD-Updater/issues/51)) ([4446086](https://github.com/magrhino/WUD-Updater/commit/44460864c1699f2701d134072bd30e6ef5775f30))

## [0.14.1](https://github.com/magrhino/WUD-Updater/compare/v0.14.0...v0.14.1) (2026-05-24)


### Bug Fixes

* **updates:** handle pinned release self-updates ([d0f7b4e](https://github.com/magrhino/WUD-Updater/commit/d0f7b4e12038edf07b0672c99a1074b1cfe59f70))
* **updates:** pull release self-update image directly ([d473715](https://github.com/magrhino/WUD-Updater/commit/d4737157cd9bb1407553b1795a351442e5c5f756))

## [0.14.0](https://github.com/magrhino/WUD-Updater/compare/v0.13.0...v0.14.0) (2026-05-24)


### Features

* **updater:** Add prompted tag exclusions to the updater flow ([#48](https://github.com/magrhino/WUD-Updater/issues/48)) ([6ce34ce](https://github.com/magrhino/WUD-Updater/commit/6ce34cec024a96a88b0cc65832fdcd5de195992f))

## [0.13.0](https://github.com/magrhino/WUD-Updater/compare/v0.12.3...v0.13.0) (2026-05-23)


### Features

* **updates:** default host wrapper to python ([#45](https://github.com/magrhino/WUD-Updater/issues/45)) ([04ab55d](https://github.com/magrhino/WUD-Updater/commit/04ab55dcb673051326e51d5a70e86261a576f9f0))


### Bug Fixes

* **updates:** Fix WUD-Updater self-update fallback target ([#47](https://github.com/magrhino/WUD-Updater/issues/47)) ([3e2d268](https://github.com/magrhino/WUD-Updater/commit/3e2d26865304ef7dea97b463f29eac94c663db21))

## [0.12.3](https://github.com/magrhino/WUD-Updater/compare/v0.12.2...v0.12.3) (2026-05-21)


### Bug Fixes

* **updater:** record preflight-skipped audit rows ([ba9026f](https://github.com/magrhino/WUD-Updater/commit/ba9026f718cb2948ae31c720156b9b26cb8eec97))
* **updater:** report bind-mount preflight failures ([a23635e](https://github.com/magrhino/WUD-Updater/commit/a23635e76f09d47ca613f383d6c96d04160ca92c))

## [0.12.2](https://github.com/magrhino/WUD-Updater/compare/v0.12.1...v0.12.2) (2026-05-21)


### Bug Fixes

* **compose:** validate mapped host project directories ([#41](https://github.com/magrhino/WUD-Updater/issues/41)) ([6f1c3bb](https://github.com/magrhino/WUD-Updater/commit/6f1c3bbb738e4c1d11db31ac8d5366789f29c92f))

## [0.12.1](https://github.com/magrhino/WUD-Updater/compare/v0.12.0...v0.12.1) (2026-05-21)


### Bug Fixes

* **updater:** Warn on Compose bind mounts that resolve only inside the helper container ([#39](https://github.com/magrhino/WUD-Updater/issues/39)) ([7ac9399](https://github.com/magrhino/WUD-Updater/commit/7ac93994200cf3699b20d6d98213128ed0ecf550))

## [0.12.0](https://github.com/magrhino/WUD-Updater/compare/v0.11.1...v0.12.0) (2026-05-20)


### Features

* **db:** Use the existing SQLite3 DB for updater state ([#38](https://github.com/magrhino/WUD-Updater/issues/38)) ([ecc0829](https://github.com/magrhino/WUD-Updater/commit/ecc0829a29a1ed485bfb5b17eb2ea7436348c0dc))


### Bug Fixes

* **updater:** scope network consumer updates to matched service ([8ec7720](https://github.com/magrhino/WUD-Updater/commit/8ec77203540eec04d62dfec2d71b40779166205a))

## [0.11.1](https://github.com/magrhino/WUD-Updater/compare/v0.11.0...v0.11.1) (2026-05-20)


### Bug Fixes

* **updater:** expand network-mode lifecycle scope ([1ec9150](https://github.com/magrhino/WUD-Updater/commit/1ec9150bc1339494837b7a867c0e055ff6d185af))
* **updater:** include network-mode consumers in lifecycle scope ([19d0a33](https://github.com/magrhino/WUD-Updater/commit/19d0a33482dbb92f43a974f1948c974575daba11))

## [0.11.0](https://github.com/magrhino/WUD-Updater/compare/v0.10.1...v0.11.0) (2026-05-20)


### Features

* add startup banner release check ([4b3d99e](https://github.com/magrhino/WUD-Updater/commit/4b3d99efa481700e038aa389f713be6190fe98cd))


### Bug Fixes

* **updater:** avoid compose down for stack recreate ([a4ec1d8](https://github.com/magrhino/WUD-Updater/commit/a4ec1d897c14ac19fc77a886ba22d87344d5faad))

## [0.10.1](https://github.com/magrhino/WUD-Updater/compare/v0.10.0...v0.10.1) (2026-05-20)


### Bug Fixes

* **updater:** avoid pulling unrelated services during stack recreate ([b9b6da1](https://github.com/magrhino/WUD-Updater/commit/b9b6da15961f94346fec0efa7bf6750c995b22a3))

## [0.10.0](https://github.com/magrhino/WUD-Updater/compare/v0.9.2...v0.10.0) (2026-05-19)


### Features

* **updater:** allow service label to force stack recreation ([601f4bc](https://github.com/magrhino/WUD-Updater/commit/601f4bcaf3acc1a76bbf41cdc57c19ae0cf59514))


### Bug Fixes

* **updater:** map compose services from structured config ([1b74d5a](https://github.com/magrhino/WUD-Updater/commit/1b74d5a76630e74842a37f9fee0fd58e2dd2bb82))

## [0.9.2](https://github.com/magrhino/WUD-Updater/compare/v0.9.1...v0.9.2) (2026-05-19)


### Bug Fixes

* **ui:** omit empty rich panel style ([27a8fb2](https://github.com/magrhino/WUD-Updater/commit/27a8fb2be73389c5b4f8ab7adec907de88cd8bd3))

## [0.9.1](https://github.com/magrhino/WUD-Updater/compare/v0.9.0...v0.9.1) (2026-05-19)


### Bug Fixes

* **updates:** Fix tag update confirmation flow and harden compose tag rewrites ([#30](https://github.com/magrhino/WUD-Updater/issues/30)) ([e083d49](https://github.com/magrhino/WUD-Updater/commit/e083d4976ce53e6b4e31ba9ff4e2e9594c2433ba))

## [0.9.0](https://github.com/magrhino/WUD-Updater/compare/v0.8.0...v0.9.0) (2026-05-19)


### Features

* **updater:** Add tag override validation for WUD updates ([#28](https://github.com/magrhino/WUD-Updater/issues/28)) ([feb84c5](https://github.com/magrhino/WUD-Updater/commit/feb84c54ee39d55853ca9dc2c881ec737f241680))

## [0.8.0](https://github.com/magrhino/WUD-Updater/compare/v0.7.0...v0.8.0) (2026-05-19)


### Features

* **cli:** add rich terminal improvements ([#26](https://github.com/magrhino/WUD-Updater/issues/26)) ([d46170f](https://github.com/magrhino/WUD-Updater/commit/d46170ff7892337b63b9f34f8d338de219ec26f8))

## [0.7.0](https://github.com/magrhino/WUD-Updater/compare/v0.6.0...v0.7.0) (2026-05-19)


### Features

* **ci:** Add CodeQL analysis workflow configuration ([093ae59](https://github.com/magrhino/WUD-Updater/commit/093ae5991a8991134d057922e427a58b1d96429b))


### Bug Fixes

* **updater:** write default error reports for failed updates ([58c2696](https://github.com/magrhino/WUD-Updater/commit/58c2696b167c1ed547d677bd5ed703e34db7f19d))


### Documentation

* **truenas:** clarify status helper behavior ([3ad3c6f](https://github.com/magrhino/WUD-Updater/commit/3ad3c6f12abdcb9d664a33cef564b0427b72885a))

## [0.6.0](https://github.com/magrhino/WUD-Updater/compare/v0.5.0...v0.6.0) (2026-05-19)


### Features

* **truenas:** Switch TrueNAS status checks to a local helper container ([#23](https://github.com/magrhino/WUD-Updater/issues/23)) ([b780b18](https://github.com/magrhino/WUD-Updater/commit/b780b1866386bbd36c812c471c5e6ca7fb70b780))

## [0.5.0](https://github.com/magrhino/WUD-Updater/compare/v0.4.3...v0.5.0) (2026-05-18)


### Features

* **db:** Add SQLite persistence validation for the updater ([#20](https://github.com/magrhino/WUD-Updater/issues/20)) ([0400154](https://github.com/magrhino/WUD-Updater/commit/04001546d32316e2a69c3f7a45c1aa3af0e31f94))


### Bug Fixes

* **updates:** handle unreachable TrueNAS and interrupted prompts ([d0d2946](https://github.com/magrhino/WUD-Updater/commit/d0d294671f89bbf87f9b63320edfa6dce28f3918))


### Documentation

* **truenas:** align api client example with secret-file auth ([2ed9c56](https://github.com/magrhino/WUD-Updater/commit/2ed9c5698fe8c20ab20fdc690999db21d30c1eec))

## [0.4.3](https://github.com/magrhino/WUD-Updater/compare/v0.4.2...v0.4.3) (2026-05-18)


### Bug Fixes

* **logs:** create generated logs exclusively ([ac405fc](https://github.com/magrhino/WUD-Updater/commit/ac405fc8b19d4014c3809a01c1e966ba63d88269))
* **wud:** standardize release-note curl handling ([77c098c](https://github.com/magrhino/WUD-Updater/commit/77c098c3b93042f9cecd94c64bf2caf2f3b535e5))

## [0.4.2](https://github.com/magrhino/WUD-Updater/compare/v0.4.1...v0.4.2) (2026-05-18)


### Bug Fixes

* **wud:** harden discord webhook payloads ([58029cc](https://github.com/magrhino/WUD-Updater/commit/58029cc454eb21739bb636db14cfa4a3c8cf3ddd))


### Documentation

* **github:** add contributor templates ([#15](https://github.com/magrhino/WUD-Updater/issues/15)) ([3349713](https://github.com/magrhino/WUD-Updater/commit/3349713e818450d6ab9e93b35600a5a02a6ff60c))

## [0.4.1](https://github.com/magrhino/WUD-Updater/compare/v0.4.0...v0.4.1) (2026-05-18)


### Bug Fixes

* **logs:** move default updater logs out of docker root ([3d42e94](https://github.com/magrhino/WUD-Updater/commit/3d42e941830fdefa833c090413372cc8de1570bd))
* **logs:** move default updater logs out of docker root ([9aeff64](https://github.com/magrhino/WUD-Updater/commit/9aeff64cd43f01eec92e44d91ae0d2b7d0818bec))


### Documentation

* **changelog:** note updater log directory change ([1d7de0f](https://github.com/magrhino/WUD-Updater/commit/1d7de0ffec29c6c38f277415d9f6c6df9e9794cd))
* **docker:** add hardened socket proxy compose example ([147c75a](https://github.com/magrhino/WUD-Updater/commit/147c75afd48fb72daddbc6113db20186bd4c4575))
* **docker:** use published image in compose example ([cdc66ff](https://github.com/magrhino/WUD-Updater/commit/cdc66ff281623a9061b0fd08c29a5dec7282df54))
* Move temlpate.env and document ([1ac0bf3](https://github.com/magrhino/WUD-Updater/commit/1ac0bf311938e8c72d66b1e4e4dacbf4eaac3740))

## [0.4.0](https://github.com/magrhino/WUD-Updater/compare/v0.3.0...v0.4.0) (2026-05-18)


### Features

* **python:** Archive Bash updater and sync WUD scripts ([#11](https://github.com/magrhino/WUD-Updater/issues/11)) ([240d096](https://github.com/magrhino/WUD-Updater/commit/240d09603310b79a3471f3432fd0a7f3e8fe5cfc))

## [0.3.0](https://github.com/magrhino/WUD-Updater/compare/v0.2.0...v0.3.0) (2026-05-18)


### Features

* **container:** add WUD script startup sync ([95a9a96](https://github.com/magrhino/WUD-Updater/commit/95a9a96259786fddfe8ecad8d7c59d0e7b51f70b))

## [0.2.0](https://github.com/magrhino/WUD-Updater/compare/v0.1.0...v0.2.0) (2026-05-18)


### Features

* **updater:** make Python updater default ([2ef6d95](https://github.com/magrhino/WUD-Updater/commit/2ef6d95e29f269429421bc270eb914ade0b98c1a))


### Documentation

* **changelog:** add Python updater default entry ([eeb85ba](https://github.com/magrhino/WUD-Updater/commit/eeb85ba9eb7c594f5efba56ea45fa4c0a7b4658a))

## 0.1.0 (2026-05-18)


### Features

* **docker:** add deployable updater image ([be76783](https://github.com/magrhino/WUD-Updater/commit/be76783647b299c1b93cfd1ac3b6aef362e900ac))
* **python:** add docker compose subprocess layer ([c5b1195](https://github.com/magrhino/WUD-Updater/commit/c5b1195ca5b9e4e261e0b8413fa6f4af137becef))
* **python:** add updater package skeleton ([557c360](https://github.com/magrhino/WUD-Updater/commit/557c36069a28c5d759e489a67ec5939b1ad5e720))
* scaffold wud updater ([1700332](https://github.com/magrhino/WUD-Updater/commit/17003321d23fb8775da4db0a6782b372f626d0ec))
* **updater:** add opt-in compose tag updates ([4a2bfca](https://github.com/magrhino/WUD-Updater/commit/4a2bfcacbdbb1b3b3e96691666690178ff8f89d3))
* **updater:** add opt-in Python update-from-wud ([65199e5](https://github.com/magrhino/WUD-Updater/commit/65199e556f0caddbae704888feca0e924be4a635))
* **updates:** add interactive image selector ([79cdae0](https://github.com/magrhino/WUD-Updater/commit/79cdae078a7cba5392aca20e2734ca137b6a1e49))
* **updates:** add no-sudo Python wrapper mode ([908a35a](https://github.com/magrhino/WUD-Updater/commit/908a35a114c39f102f7e4ef1570829d9830c4033))
* **updates:** add opt-in python wrapper parity ([4051375](https://github.com/magrhino/WUD-Updater/commit/4051375dc95d7f455476888a304f50c266192b0b))
* **updates:** add python updates wrapper ([01d5258](https://github.com/magrhino/WUD-Updater/commit/01d525855268aa042291fd61e5abcf529e2d5872))
* **wud-file:** add Python WUD lock cleanup helpers ([1591deb](https://github.com/magrhino/WUD-Updater/commit/1591deb2571d84c3ac6e3664c89d48ba1d7d4418))
* **wud:** add Python WUD parsing parity helpers ([fb8bae6](https://github.com/magrhino/WUD-Updater/commit/fb8bae61f331ac69607ab0b7b64144a558648bc0))


### Bug Fixes

* **ci:** install dev dependencies in workflow venv ([49b1c21](https://github.com/magrhino/WUD-Updater/commit/49b1c21d5543b92193c13e85d66496ac36bd1da7))
* **command:** handle subprocess launch failures ([a37312e](https://github.com/magrhino/WUD-Updater/commit/a37312e47d432e409ac110f2e16cc02cc5936311))
* **compose:** align python docker layer with shell behavior ([0918c9c](https://github.com/magrhino/WUD-Updater/commit/0918c9c6daf062258e8396fd3108a680a12eb44f))
* **compose:** preserve recovery behavior in python layer ([bdf3edd](https://github.com/magrhino/WUD-Updater/commit/bdf3edd9759e3259f6c2b153756274d7e9c857b4))
* **python:** align config defaults and version floor ([26d99dc](https://github.com/magrhino/WUD-Updater/commit/26d99dcca8e2701d13ef34bef3c3a7cf8bff5540))
* **updater:** preserve wud output ownership under sudo ([ac879a7](https://github.com/magrhino/WUD-Updater/commit/ac879a7002712c302f6350e6d64739f781e0c88f))
* **updater:** restore WUD lines on tag backup failure ([5086aa0](https://github.com/magrhino/WUD-Updater/commit/5086aa095f369be4fbcb995c2c42079fa63fed6e))
* **updates:** preserve python wrapper opt-in dispatch ([58acfce](https://github.com/magrhino/WUD-Updater/commit/58acfce879c5d504ab6ce0098a408f78661fc0eb))
* **updates:** validate WUD selections before updater handoff ([97946bd](https://github.com/magrhino/WUD-Updater/commit/97946bd71b9ac67f132caea2c8b8c58c0a465f7a))
* use home docker defaults and valid release payload ([c512d1e](https://github.com/magrhino/WUD-Updater/commit/c512d1e87a8d4a29e6e8531e2d3504f1537547c9))
* **wud:** preserve todo file shared access ([1f5e9a9](https://github.com/magrhino/WUD-Updater/commit/1f5e9a915fde6e1471a27f147c904fae17253707))
* **wud:** stop generated digests from blocking updates ([d12be85](https://github.com/magrhino/WUD-Updater/commit/d12be856bc0acf01d2da3bb98026443dc093fa84))
* **wud:** suppress trap-only cleanup shellcheck warning ([a28e144](https://github.com/magrhino/WUD-Updater/commit/a28e1449bb9b24159e498a6899594b39b3aceae0))
* **wud:** surface rewrite and semver failures ([1be85df](https://github.com/magrhino/WUD-Updater/commit/1be85dff1b5988679b8216108eac63a5188f4abe))
* **wud:** synchronize todo file rewrites ([bd98adc](https://github.com/magrhino/WUD-Updater/commit/bd98adce192613b730a4553084f963bb74efbc6f))


### Documentation

* **agents:** tune context guidance ([196f8b1](https://github.com/magrhino/WUD-Updater/commit/196f8b12f32e4b957f7fe2db9950b58bdec0a57d))
* **changelog:** add updates wrapper entries ([c80bf99](https://github.com/magrhino/WUD-Updater/commit/c80bf99d338c6e25bd58feab61060c3c7cf70edf))
* document python refactor and changelog policy ([35be690](https://github.com/magrhino/WUD-Updater/commit/35be6907fa7922c293843fdc21ef5890992e6b51))
* initialize repo guidance and README ([930fade](https://github.com/magrhino/WUD-Updater/commit/930fadeaa765a1d7ed4e9ab3147ea5f29f4c2639))

## [Unreleased]

### Added

- Added deployment, development, container script sync, release-note notification, and WUD update flow docs under `docs/`.

### Changed

- Moved detailed deployment, development, and workflow guidance from the root README into `docs/`.
- Archived the legacy Bash updater path and moved the Docker Compose example under `docs/examples/`.
- Moved updater logs to a configurable `WUD_LOG_DIR`, defaulting to `./logs` on hosts and `/logs` in the container.

### Fixed

- Hardened entrypoint WUD script sync so mounted script destinations must be safe directories before image scripts are copied.

Release entries are authored when a release is cut. Ordinary feature and docs
work should update the relevant user-facing docs in the same change, but leave
this file alone until release prep.

Release sections use this shape:

```markdown
## [vX.Y.Z] — YYYY-MM-DD

### Added

### Changed

### Fixed
```
