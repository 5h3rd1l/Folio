import Image from "next/image";

export default function AboutSettingsPage() {
  return (
    <section className="flex items-center gap-4 py-5">
      <Image src="/brand/folio.svg" width={48} height={48} alt="" />
      <div>
        <h2 className="text-xl font-semibold">Folio</h2>
        <p className="text-sm text-muted-foreground">{process.env.NEXT_PUBLIC_APP_VERSION}</p>
      </div>
    </section>
  );
}
