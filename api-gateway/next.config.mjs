import path from 'node:path';
import { fileURLToPath } from 'node:url';

const gatewayRoot = path.dirname(fileURLToPath(import.meta.url));

/** @type {import('next').NextConfig} */
const nextConfig = {
  outputFileTracingRoot: path.resolve(gatewayRoot, '..'),
  turbopack: {
    resolveAlias: {
      '@': path.join(gatewayRoot, 'src'),
    },
  },
  webpack(config) {
    config.resolve.alias['@'] = path.join(gatewayRoot, 'src');
    return config;
  },
};

export default nextConfig;
