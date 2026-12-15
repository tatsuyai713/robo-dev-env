// SPDX-FileCopyrightText: Copyright (C) 2023-2026 Bayerische Motoren Werke Aktiengesellschaft (BMW AG)<lichtblick@bmwgroup.com>
// SPDX-License-Identifier: MPL-2.0

// This Source Code Form is subject to the terms of the Mozilla Public
// License, v2.0. If a copy of the MPL was not distributed with this
// file, You can obtain one at http://mozilla.org/MPL/2.0/

import path from "path";

import {
  ConfigParams,
  devServerConfig,
  mainConfig,
} from "@lichtblick/suite-web/src/webpackConfigs";

import packageJson from "../package.json";

const params: ConfigParams = {
  outputPath: path.resolve(__dirname, ".webpack"),
  contextPath: path.resolve(__dirname, "src"),
  entrypoint: process.env.ROBOT_VIEW === "live" ? "./observation/live.ts" : "./observation/main.tsx",
  prodSourceMap: "source-map",
  version: packageJson.version,
};

const devConfig = devServerConfig(params);
devConfig.devServer = {
  ...devConfig.devServer,
  allowedHosts: ["lichtblick", "gateway", "localhost", "127.0.0.1"],
  compress: false,
  static: { directory: "/models", publicPath: "/models", watch: false, serveIndex: false },
  client: false,
  hot: false,
  liveReload: false,
  webSocketServer: false,
  proxy: process.env.ROBOT_VIEW === "live" ? [] : [
    {
      context: ["/api"],
      target: "http://127.0.0.1:3100",
      changeOrigin: true,
    },
  ],
};

// foxglove-depcheck-used: webpack-dev-server
const createMain = mainConfig(params);
const application: typeof createMain = (env, argv) => {
  const config = createMain(env, argv);
  config.resolve = {
    ...config.resolve,
    alias: {
      ...config.resolve?.alias,
      "monaco-editor$": path.resolve(__dirname, "../node_modules/monaco-editor/esm/vs/editor/editor.main.js"),
      "fzf$": path.resolve(__dirname, "../node_modules/fzf/dist/fzf.es.js"),
    },
  };
  return config;
};
export default [devConfig, application];
