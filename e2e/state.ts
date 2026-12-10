// Where e2e/auth.setup.ts saves each signed-in browser state (session cookies: git-ignored, never committed).
export const STATE = { staff: "playwright/.auth/staff.json", buyer: "playwright/.auth/buyer.json" } as const;
