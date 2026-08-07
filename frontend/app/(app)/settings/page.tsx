import { Suspense } from "react";

import { ApiKeysSection } from "@/components/settings/ApiKeysSection";
import { ProfileSection, StoresSection } from "@/components/settings/ProfileStores";
import { ShopifySection } from "@/components/settings/ShopifySection";

export default function SettingsPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Settings</h1>
        <p className="mt-1 text-sm text-slate-500">
          Your account, connected stores, and API access.
        </p>
      </div>
      <ProfileSection />
      <StoresSection />
      <Suspense fallback={null}>
        <ShopifySection />
      </Suspense>
      <ApiKeysSection />
    </div>
  );
}
