import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';

// Static output only. The dev and preview servers bind to loopback.
// SITE_URL and SITE_BASE are set when the site is built for GitHub Pages (https://leonardalq.github.io/camper-trailer/).
// A plain local build is served from the root.
export default defineConfig({
  site: process.env.SITE_URL || 'http://127.0.0.1:8791',
  base: process.env.SITE_BASE || '/',
  server: { host: '127.0.0.1', port: 8791 },
  integrations: [
    starlight({
      title: 'Camper trailer design',
      description: 'Design, model and drawings for a one-off off-road camper trailer and its tow vehicle, a Ford Ranger Super Duty.',
      customCss: ['./src/styles/site.css', './src/styles/sheet.css'],
      components: { Footer: './src/components/Footer.astro' },
      // One entry per page. Every page keeps its URL from before the 28 Nov 2026 restructure, so old links still land,
      // and src/scripts/details.ts sends a link into a section that moved on to its new page.
      sidebar: [
        { label: 'Overview', link: '/' },
        { label: 'Truck', link: '/tow-vehicle/' },
        { label: 'Bike box', link: '/ute-garage/' },
        {
          label: 'Trailer',
          items: [
            { label: 'Overview', link: '/trailer/' },
            { label: 'Body and interior', link: '/body/' },
            { label: 'Chassis and running gear', link: '/chassis/' },
            { label: 'Power', link: '/electrical/' },
            { label: 'Water', link: '/plumbing/' },
            { label: 'Heating and air', link: '/hvac/' },
          ],
        },
        {
          label: 'Reference',
          items: [
            { label: 'Checks', link: '/checks/' },
            { label: 'Costs', link: '/costs/' },
            { label: 'Measurements', link: '/measurements/' },
            { label: 'Drawings', link: '/drawings/' },
            { label: 'Downloads', link: '/downloads/' },
            { label: 'Decisions', link: '/decisions/' },
            { label: 'Research reports', collapsed: true, items: [{ autogenerate: { directory: 'research' } }] },
          ],
        },
      ],
    }),
  ],
});
