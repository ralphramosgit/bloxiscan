import { Dashboard } from "@/components/dashboard/Dashboard";
import styles from "./page.module.css";

export default function Home() {
  return (
    <div className="wrap">
      <header className={styles.head} data-enter>
        <h1>Scan an object into a Roblox mesh</h1>
        <p className={styles.lead}>
          Film one slow circle around the object, upload the video, and get back a textured GLB of up to 20,000
          triangles, sized in metres for Roblox Studio.
        </p>
      </header>
      <Dashboard />
    </div>
  );
}
