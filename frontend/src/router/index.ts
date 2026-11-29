import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WeighHandoverView from '@/views/WeighHandoverView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/weigh_handover', name: 'weigh_handover', component: WeighHandoverView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
