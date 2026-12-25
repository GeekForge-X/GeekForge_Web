<!-- 首页共用的 V23 静态 SVG 图标库。HomeView 挂载一次，其他组件按 symbol 的 id 引用，无业务状态。 -->
<template>
  <svg
    xmlns="http://www.w3.org/2000/svg"
    width="0"
    height="0"
    style="position: absolute"
    aria-hidden="true"
  >
    <defs>
      <!-- 品牌、主控板、芯片和手柄状态。 -->
      <symbol id="logo" viewBox="0 0 24 24">
        <path d="M12 2.8 20.5 7.7v8.6L12 21.2 3.5 16.3V7.7z" />
        <path d="M16.5 8.5h-6.8l-3.2 3.4 3.2 3.6h6.8v-3.6h-4.2" stroke-width="1.8" />
      </symbol>
      <symbol id="board" viewBox="0 0 28 28">
        <path d="M5 2.5h18l2.5 2.5v18L23 25.5H5L2.5 23V5Z" fill="#253244" stroke="#afc5df" />
        <rect x="6.6" y="6.6" width="14.8" height="14.8" rx="2" fill="#445875" stroke="#a2c6ec" />
        <path d="M10 10h5v8h-5zM17.5 10v3m0 2v3" stroke="#c4daf4" />
        <path
          d="M8 4.5h12M8 23.5h12M4.5 8v12M23.5 8v12"
          stroke="#98b6d9"
          stroke-dasharray=".4 3.3"
        />
      </symbol>
      <symbol id="chip" viewBox="0 0 28 28">
        <path
          d="M8 1.5v4m4-4v4m4-4v4m4-4v4M8 22.5v4m4-4v4m4-4v4m4-4v4M1.5 8h4m-4 4h4m-4 4h4m-4 4h4M22.5 8h4m-4 4h4m-4 4h4m-4 4h4"
          stroke="#adbac8"
          stroke-width="1.85"
        />
        <path d="M8 5h13l2 2v14l-2 2H7l-2-2V8Z" fill="#2c393d" stroke="#b5ccc8" />
        <circle cx="9" cy="9" r="1" fill="#b4dace" stroke="none" />
        <path d="M10 14h8m-8 3h5" stroke="#99c6ba" />
      </symbol>
      <symbol id="padicon" viewBox="0 0 24 24">
        <path
          d="M7.4 6.4h9.2c2.2 0 3.7 1.7 4.3 4.3l1 5.4c.4 2.8-1.8 3.8-3.7 2l-3-3H8.8l-3 3c-1.9 1.8-4.1.8-3.7-2l1-5.4c.6-2.6 2.1-4.3 4.3-4.3zM5.5 10.5h5m-2.5-2.5v5"
        />
        <circle cx="16" cy="10" r=".65" fill="currentColor" />
        <circle cx="18.5" cy="12.5" r=".65" fill="currentColor" />
      </symbol>
      <!-- 回中、设置、轮组及系统监控。 -->
      <symbol id="recenter" viewBox="0 0 24 24">
        <path d="M4 10a8.2 8.2 0 1 1 1.8 7.5M4 4v6h6" />
        <circle cx="12" cy="12" r="2.3" />
      </symbol>
      <symbol id="gear" viewBox="0 0 24 24">
        <path
          d="m10 2-1 3-2 1-3-1-2 4 2 2v2l-2 2 2 4 3-1 2 1 1 3h4l1-3 2-1 3 1 2-4-2-2v-2l2-2-2-4-3 1-2-1-1-3z"
        />
        <circle cx="12" cy="12" r="3" />
      </symbol>
      <symbol id="wheel" viewBox="0 0 24 24">
        <circle cx="12" cy="12" r="9" />
        <circle cx="12" cy="12" r="3" />
        <path d="M12 3v6m0 6v6M3 12h6m6 0h6" />
      </symbol>
      <symbol id="ram" viewBox="0 0 24 24">
        <rect x="2" y="6" width="20" height="11" rx="1" />
        <path d="M5 17v3m4-3v3m3-3v3m4-3v3m4-3v3M6 9h3v5H6zm6 0h3v5h-3zm6 0h1v5h-1" />
      </symbol>
      <symbol id="temp" viewBox="0 0 24 24">
        <path d="M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0zM12 8v10" />
        <circle cx="12" cy="18" r="1.6" />
      </symbol>
      <symbol id="fan" viewBox="0 0 24 24">
        <circle cx="12" cy="12" r="2.1" />
        <path
          d="M10 10C2 9 4 1 9 2c4 1 4 5 3 8M14 11c5-6 12 0 7 4-3 2-6 0-7-2M12 14c3 7-6 11-8 5-1-4 2-6 6-6"
        />
      </symbol>
      <symbol id="wifi" viewBox="0 0 24 24">
        <path d="M2 8a16 16 0 0 1 20 0M5 12a11 11 0 0 1 14 0m-11 4a6 6 0 0 1 8 0" />
        <circle cx="12" cy="20" r=".8" fill="currentColor" />
      </symbol>
      <symbol id="signal" viewBox="0 0 24 24">
        <path d="M4 20v-4m5 4v-8m5 8V8m5 12V3" stroke-width="3" />
      </symbol>
      <!-- 灯光、日夜标识和原型保留图形。 -->
      <symbol id="bulb" viewBox="0 0 24 24">
        <path d="M9 18h6m-5 3h4M8 15c0-2-3-3-3-7a7 7 0 1 1 14 0c0 4-3 5-3 7z" />
      </symbol>
      <symbol id="irIcon" viewBox="0 0 24 24">
        <circle cx="12" cy="12" r="2" />
        <path d="M8 8a6 6 0 0 0 0 8m8-8a6 6 0 0 1 0 8M4 4a11 11 0 0 0 0 16M20 4a11 11 0 0 1 0 16" />
      </symbol>
      <symbol id="sun" viewBox="0 0 24 24">
        <circle cx="12" cy="12" r="4" />
        <path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2" />
      </symbol>
      <symbol id="moon" viewBox="0 0 24 24">
        <path d="M21 15a9 9 0 0 1-12-12 9 9 0 1 0 12 12z" />
      </symbol>
      <symbol id="aperture" viewBox="0 0 24 24">
        <circle cx="12" cy="12" r="9" />
        <path d="m8 4 6 10m6-7H9m12 8-6-10M16 20 10 10M4 17h11M3 9l6 10" />
      </symbol>
      <symbol id="laser" viewBox="0 0 24 24">
        <path d="M3 20 13 10m3-7v4m0 6v4m-7-7h4m6 0h4m-12-5 2 2m6 6 2 2m0-10-2 2" />
        <circle cx="16" cy="10" r="1.5" />
      </symbol>
      <symbol id="payload" viewBox="0 0 24 24">
        <rect x="3" y="7" width="13" height="10" rx="3" />
        <path d="M16 10h5v4h-5M6 7V4m4 3V4M6 17v3m4-3v3" />
      </symbol>
      <!-- 视频、声音、HUD、画面适配与全屏。 -->
      <symbol id="camera" viewBox="0 0 24 24">
        <rect x="2" y="5" width="14" height="14" rx="2" />
        <path d="m16 10 6-4v12l-6-4" />
      </symbol>
      <symbol id="cameraoff" viewBox="0 0 24 24">
        <path d="m3 3 18 18M2 8v9a2 2 0 0 0 2 2h12M7 5h7a2 2 0 0 1 2 2v3l6-4v12l-3-2" />
      </symbol>
      <symbol id="volume" viewBox="0 0 24 24">
        <path d="M3 9h4l5-5v16l-5-5H3zM16 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14" />
      </symbol>
      <symbol id="micOn" viewBox="0 0 24 24">
        <rect x="9" y="2" width="6" height="12" rx="3" />
        <path d="M5 10v1a7 7 0 0 0 14 0v-1M12 18v4M8 22h8" />
      </symbol>
      <symbol id="micOff" viewBox="0 0 24 24">
        <path d="M3 3l18 18M9 5a3 3 0 0 1 6 0v6M9 9v2a3 3 0 0 0 4 3M5 10v1a7 7 0 0 0 11 6M19 10v1l-.5 2M12 18v4M8 22h8" />
      </symbol>
      <symbol id="mute" viewBox="0 0 24 24">
        <path d="M3 9h4l5-5v16l-5-5H3zM16 9l6 6m0-6-6 6" />
      </symbol>
      <symbol id="hudicon" viewBox="0 0 24 24">
        <path d="M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6M12 8v8m-4-4h8" />
      </symbol>
      <symbol id="cover17" viewBox="0 0 24 24">
        <path d="M3 9V4h6m6 0h6v5m0 6v5h-6m-6 0H3v-5" />
        <path d="m4 5 5 5m6 0 5-5M4 19l5-5m6 0 5 5" />
      </symbol>
      <symbol id="fit" viewBox="0 0 24 24">
        <rect x="3" y="4" width="18" height="16" rx="2" />
        <path d="M3 8h18M3 16h18" stroke-dasharray="2 2" />
        <path d="M8 12h8" />
      </symbol>
      <symbol id="full" viewBox="0 0 24 24">
        <path d="M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6" />
      </symbol>
      <!-- 视觉算法与网络统计。 -->
      <symbol id="vision" viewBox="0 0 24 24">
        <path d="M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6" />
        <circle cx="12" cy="12" r="3" />
      </symbol>
      <symbol id="network" viewBox="0 0 24 24">
        <rect x="9" y="2" width="6" height="6" rx="1" />
        <rect x="2" y="16" width="6" height="6" rx="1" />
        <rect x="16" y="16" width="6" height="6" rx="1" />
        <path d="M12 8v4M5 16v-4h14v4" />
      </symbol>
      <symbol id="latency" viewBox="0 0 24 24">
        <circle cx="12" cy="13" r="8" />
        <path d="M12 9v4l3 2M9 2h6M12 2v3m6 1 2-2" />
      </symbol>
    </defs>
  </svg>
</template>
