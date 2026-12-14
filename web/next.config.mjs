/** @type {import('next').NextConfig} */
const nextConfig = {
  output: 'standalone',
  poweredByHeader: false,
  async redirects() {
    return [
      // 基础语音页已下线：根路径统一跳转正式工作台
      { source: '/', destination: '/consult-v2', permanent: true },
    ];
  },
};
export default nextConfig;
