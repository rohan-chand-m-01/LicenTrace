import { SignIn } from "@clerk/nextjs";
import { BrandLogo } from "@/components/BrandLogo";
import { redirect } from "next/navigation";

export default function SignInPage() {
  if (!process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY) redirect("/dashboard");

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
          <SignIn forceRedirectUrl="/dashboard" />
        </div>
      </div>
    </div>
  );
}

