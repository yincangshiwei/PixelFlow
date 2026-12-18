<script lang="ts">
// 本地插图，仅用于未开放工具的布局示例，与工作区文件和处理引擎隔离。
export const samples=[
 ['橘橙_01.png','#fc7625'],['暮青_02.png','#559789'],['雾蓝_03.png','#658fcb'],['橘橙_01.png','#f1a13b'],
 ['樱粉_04.png','#e9a5ad'],['岩灰_05.png','#61666b'],['香槟_06.png','#c5aa80'],['墨绿_07.png','#194c43']
].map(([name,color],id)=>({id,name,color,w:id===2?3600:3000,h:id===5?2400:3000}))
</script>
<script setup lang="ts">
defineProps<{item?:{color:string}}>()
</script>
<template>
  <svg v-if="item" class="asset" viewBox="0 0 480 308" :style="{color:item.color}" aria-hidden="true"><use href="#pf-camera"/></svg>
  <svg v-else width="0" height="0" aria-hidden="true" style="position:absolute;overflow:hidden">
    <defs>
      <linearGradient id="pf-silver" x2="0" y2="1">
        <stop stop-color="#fafafa"/><stop offset=".046" stop-color="#cacbca"/><stop offset=".11" stop-color="#eff0eb"/><stop offset=".64" stop-color="#d6d6d3"/><stop offset=".97" stop-color="#afb0b0"/><stop offset="1" stop-color="#717373"/>
      </linearGradient>
      <linearGradient id="pf-sides">
        <stop stop-color="#121318" stop-opacity=".55"/><stop offset=".025" stop-color="#05060b" stop-opacity=".16"/>
        <stop offset=".07" stop-color="#ffffff" stop-opacity=".2"/><stop offset=".155" stop-color="#ffffff" stop-opacity="0"/>
        <stop offset=".84" stop-color="#ffffff" stop-opacity="0"/><stop offset=".92" stop-color="#08080d" stop-opacity=".1"/>
        <stop offset=".969" stop-color="#0d1014" stop-opacity=".35"/><stop offset=".99" stop-color="#030306" stop-opacity=".55"/><stop offset="1" stop-color="#070809" stop-opacity=".8"/>
      </linearGradient>
      <linearGradient id="pf-band" x2="0" y2="1">
        <stop stop-color="#060807" stop-opacity=".37"/><stop offset=".045" stop-color="#553200" stop-opacity=".07"/>
        <stop offset=".2" stop-color="#fff" stop-opacity=".06"/><stop offset=".91" stop-color="#070708" stop-opacity=".11"/><stop offset="1" stop-color="#090908" stop-opacity=".42"/>
      </linearGradient>
      <linearGradient id="pf-knob">
        <stop stop-color="#555653"/><stop offset=".13" stop-color="#eeefea"/><stop offset=".29" stop-color="#c9c7bf"/><stop offset=".42" stop-color="#f8faf8"/><stop offset=".65" stop-color="#878783"/><stop offset=".88" stop-color="#c6c6c1"/><stop offset="1" stop-color="#555651"/>
      </linearGradient>
      <linearGradient id="pf-metal" x1=".16" y1="0" x2=".84" y2="1">
        <stop stop-color="#f2f0e9"/><stop offset=".09" stop-color="#c9cacc"/><stop offset=".25" stop-color="#626467"/><stop offset=".44" stop-color="#e3e2da"/><stop offset=".59" stop-color="#57595c"/><stop offset=".83" stop-color="#bfc0bd"/><stop offset=".95" stop-color="#d9dbdc"/><stop offset="1" stop-color="#6d716f"/>
      </linearGradient>
      <linearGradient id="pf-ring" x1=".2" y1="0" x2=".8" y2="1">
        <stop stop-color="#636363"/><stop offset=".24" stop-color="#282a2e"/><stop offset=".58" stop-color="#131518"/><stop offset=".88" stop-color="#060708"/><stop offset="1" stop-color="#414041"/>
      </linearGradient>
      <radialGradient id="pf-glass" cx=".47" cy=".42" r=".61">
        <stop stop-color="#0c0c13"/><stop offset=".26" stop-color="#0f0c18"/><stop offset=".47" stop-color="#25233c"/><stop offset=".65" stop-color="#131a23"/><stop offset=".79" stop-color="#132329"/><stop offset=".94" stop-color="#050609"/><stop offset="1" stop-color="#48454b"/>
      </radialGradient>
      <linearGradient id="pf-reflex" x2=".16" y2="1">
        <stop stop-color="#efc2ff" stop-opacity=".7"/><stop offset=".48" stop-color="#856bbb" stop-opacity=".36"/><stop offset="1" stop-color="#4549be" stop-opacity="0"/>
      </linearGradient>
      <pattern id="pf-dial" width="4" height="3" patternUnits="userSpaceOnUse">
        <path d="M1 0V3" stroke="#242626" stroke-width="1.8" opacity=".75"/><path d="M3 0V3" stroke="#fff" stroke-width=".7"/>
      </pattern>
      <pattern id="pf-grain" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(21)">
        <path d="M1 0v3m4 1v2" stroke="#060501" stroke-width="2.3" opacity=".12"/>
        <path d="M2 1v2m4 2v2" stroke="#ffffff" stroke-width="1.5" opacity=".14"/>
      </pattern>
      <pattern id="pf-flash" width="4" height="6" patternUnits="userSpaceOnUse">
        <rect width="4" height="6" fill="#dfddd3"/><path d="M.7 0V6M0 5h4" stroke="#767774" stroke-width="1.25"/><path d="M2 0V6" stroke="#fff"/>
      </pattern>
      <path id="pf-arc-top" d="M207 178a77 77 0 0 1 154 0"/>
      <path id="pf-arc-bottom" d="M199 178a85 85 0 0 0 170 0"/>
      <symbol id="pf-camera" viewBox="0 0 480 308">
        <g stroke="#555554" stroke-width="1.3">
          <rect x="20" y="20" width="440" height="271" rx="27" fill="url(#pf-silver)"/>
          <rect x="143" y="9" width="38" height="12" rx="4" fill="url(#pf-knob)"/>
          <rect x="153" y="4" width="20" height="6" rx="2" fill="#323230"/>
          <rect x="370" y="3" width="60" height="17" rx="3" fill="url(#pf-knob)"/>
          <rect x="370" y="6" width="60" height="11" fill="url(#pf-dial)"/>
          <rect x="59" y="1" width="58" height="20" rx="3" fill="url(#pf-knob)"/>
          <rect x="60" y="5" width="56" height="13" fill="url(#pf-dial)"/>
          <rect x="4" y="97" width="32" height="23" rx="10" fill="none" stroke="url(#pf-metal)" stroke-width="7"/>
          <rect x="444" y="97" width="32" height="23" rx="10" fill="none" stroke="url(#pf-metal)" stroke-width="7"/>
        </g>
        <rect x="20" y="94" width="440" height="176" fill="currentColor"/>
        <rect x="20" y="94" width="440" height="176" fill="url(#pf-grain)"/>
        <rect x="20" y="94" width="440" height="176" fill="url(#pf-band)"/>
        <rect x="20" y="20" width="440" height="271" rx="27" fill="url(#pf-sides)"/>
        <path d="M34 26H444" stroke="#fff" stroke-width="2" opacity=".75"/>
        <path d="M20 92h440M20 271h440" stroke="#444340" stroke-width="3"/>
        <rect x="48" y="34" width="96" height="46" rx="7" fill="#3b3a37" stroke="#fbfaf9" stroke-width="2"/>
        <rect x="52" y="38" width="88" height="38" rx="4" fill="url(#pf-flash)"/>
        <rect x="160" y="40" width="36" height="32" rx="5" fill="url(#pf-ring)" stroke="#666"/>
        <circle cx="178" cy="56" r="12" fill="url(#pf-glass)"/><circle cx="175" cy="53" r="4" fill="#9ac6bf" opacity=".6"/>
        <rect x="362" y="35" width="64" height="44" rx="7" fill="#202023" stroke="#f1f2ed" stroke-width="2"/>
        <rect x="367" y="40" width="54" height="34" rx="4" fill="url(#pf-glass)" stroke="#4a4e4e" stroke-width="2"/>
        <path d="M370 43h41l-29 18h-12z" fill="url(#pf-reflex)" opacity=".7"/>
        <text x="222" y="58" fill="#292b2a" font-family="Arial,sans-serif" font-weight="900" font-size="19" letter-spacing="3">FORMA</text>
        <path d="M330 44l-6 14h8l-3 8 12-15h-9l6-7z" fill="#bd5823"/>
        <rect x="59" y="113" width="29" height="137" rx="14" fill="#111" opacity=".22"/>
        <rect x="56" y="109" width="26" height="137" rx="13" fill="currentColor"/>
        <rect x="56" y="109" width="26" height="137" rx="13" fill="url(#pf-sides)"/>
        <rect x="56" y="109" width="26" height="137" rx="13" fill="url(#pf-grain)"/>
        <circle cx="139" cy="139" r="18" fill="#141618" opacity=".26"/>
        <circle cx="138" cy="137" r="17" fill="url(#pf-metal)"/><circle cx="138" cy="137" r="12" fill="url(#pf-ring)"/>
        <circle cx="138" cy="137" r="7" fill="#080b0c"/><circle cx="136" cy="135" r="2" fill="#fff" opacity=".32"/>
        <rect x="79" y="277" width="66" height="6" rx="2" fill="#777773"/>
        <text x="424" y="254" text-anchor="end" font-size="14" fill="#fff" opacity=".88" font-family="Arial,sans-serif" font-weight="bold" letter-spacing="1">35s</text>
        <g cx="284" cy="178">
          <circle cx="288" cy="183" r="123" fill="#0e0c09" opacity=".22"/>
          <circle cx="284" cy="178" r="122" fill="url(#pf-metal)" stroke="#343535" stroke-width="1.6"/>
          <circle cx="284" cy="178" r="116" fill="#1b1d20" stroke="#eee" stroke-width="1"/>
          <circle cx="284" cy="178" r="111" fill="#181b1d" stroke="#777777" stroke-width="7.5" stroke-dasharray="1.4 3.4"/>
          <circle cx="284" cy="178" r="105" fill="url(#pf-ring)" stroke="#080a0a" stroke-width="3"/>
          <circle cx="284" cy="178" r="96" fill="#1b1b1d" stroke="#66686c" stroke-width="1.5"/>
          <circle cx="284" cy="178" r="93" fill="none" stroke="#0e1012" stroke-width="3"/>
          <g fill="#e8e9e7" font-size="9.5" font-family="Arial,sans-serif" font-weight="600" letter-spacing="2" text-anchor="middle">
            <text><textPath href="#pf-arc-top" startOffset="50%">F O R M A &#160; OPTICAL</textPath></text>
            <text><textPath href="#pf-arc-bottom" startOffset="50%">1:2.8 &#160; / &#160; f = 35 mm</textPath></text>
          </g>
          <circle cx="202" cy="178" r="3" fill="#e5462a"/><circle cx="366" cy="178" r="2" fill="#ccc"/>
          <circle cx="284" cy="178" r="71" fill="#060809" stroke="#55575a" stroke-width="1.6"/>
          <circle cx="284" cy="178" r="65" fill="none" stroke="url(#pf-ring)" stroke-width="6"/>
          <circle cx="284" cy="178" r="59" fill="url(#pf-glass)" stroke="#44454c"/>
          <circle cx="284" cy="178" r="45" fill="none" stroke="#77717f" stroke-width="1" opacity=".48"/>
          <circle cx="284" cy="178" r="32" fill="#030608" stroke="#282f3a" stroke-width="3"/>
          <circle cx="284" cy="178" r="19" fill="#020204" stroke="#17151b"/>
          <ellipse cx="273" cy="147" rx="35" ry="20" transform="rotate(-16 273 147)" fill="url(#pf-reflex)"/>
          <path d="M244 155q18-27 47-25l-7 12q-17 1-32 18z" fill="#fff" opacity=".28"/>
          <path d="M286 151l8-16 11 3-10 16z" fill="#d9dcff" opacity=".35"/>
          <circle cx="268" cy="161" r="7" fill="#d7dadf" opacity=".69"/><circle cx="277" cy="168" r="3" fill="#94e4dd" opacity=".65"/>
          <path d="M256 223q40 10 71-31c-9 32-41 46-71 31" fill="#64c5ba" opacity=".38"/>
          <ellipse cx="305" cy="202" rx="11" ry="5" transform="rotate(-38 305 202)" fill="#e49865" opacity=".36"/>
        </g>
      </symbol>
    </defs>
  </svg>
</template>
