# Vendored frontend libraries

These files are served as-is by the WebUI. There is no build step and nothing is loaded from a CDN, so the page works offline and under `Content-Security-Policy: default-src 'self'`.

| File | Source | Version | License |
|---|---|---|---|
| `htm-preact.module.js` | `htm` npm package, file `preact/standalone.module.js` (htm bundled with Preact 10 and its hooks) | htm 3.1.1 | htm: Apache-2.0 (`LICENSE-htm.txt`); bundled Preact: MIT (`LICENSE-preact.txt`) |

- npm tarball integrity: `sha512-983Vyg8NwUE7JkZ6NmOqpCZ+sh1bKv2iYTlUkzlWmA5JD2acKoxd4KVxbMmxX/85mtfdnDmTFoNKcg5DGAvxNQ==` (https://registry.npmjs.org/htm/-/htm-3.1.1.tgz)
- SHA-256 of `htm-preact.module.js`: `72284e8e9079c87817145df1110f74e8a2aa040b2fc384922e18dfcb46fc1fd7`
- `LICENSE-preact.txt` is taken from the preact 10.5.15 npm package (integrity `sha512-5chK29n6QcJc3m1lVrKQSQ+V7K1Gb8HeQY6FViQ5AxCAEGu3DaHffWNDkC9+miZgsLvbvU9rxbV1qinGHMHzqA==`).

To upgrade, replace the file from the new htm release, update this table and the checksum, and run the WebUI tests.

设置页使用 lucide-static 0.468.0 官方 SVG 文件。许可声明见 [LICENSE-lucide.txt](LICENSE-lucide.txt)。
