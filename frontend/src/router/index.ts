import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import PlacementView from '@/views/PlacementView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/placement', name: 'placement', component: PlacementView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
