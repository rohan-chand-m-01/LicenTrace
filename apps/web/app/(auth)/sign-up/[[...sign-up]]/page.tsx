"use client";

import { SignUp } from "@clerk/nextjs";
import { BrandLogo } from "@/components/BrandLogo";
import Link from "next/link";

export default function SignUpPage() {
  return (
    <div className="min-h-screen bg-[#0f1117] text-white flex items-center justify-center px-6">
      <div className="w-full max-w-md">
        <div className="mb-6 text-center">
          <h1 className="flex justify-center"><BrandLogo className="w-[250px]" inverted priority /></h1>
          <p className="mt-3 text-sm text-white/60">
            Autonomous Compliance OS
          </p>
        </div>
        <div className="rounded-xl border border-white/10 bg-white/5 p-4 shadow-2xl">
          {process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY ? (
            <SignUp />
          ) : (
            <div className="space-y-4 text-center text-sm text-white/70">
              <p>Account creation is not configured in this local workspace.</p>
              <Link className="inline-flex rounded-lg bg-white/10 px-4 py-2 font-medium text-white hover:bg-white/15" href="/dashboard">
                Continue to dashboard
              </Link>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

