/** The Markdown files that have a page, in the order of the navigation. Links to all others go to GitHub. */
export const groups = [
  {
    name: "Robot skills",
    guides: [
      {
        slug: "first-skill",
        file: "docs/first-skill.md",
        summary: "Teach a simulated arm to draw a house. You need no robot.",
      },
      {
        slug: "write-a-skill",
        file: "docs/write-a-skill.md",
        summary: "The three files of a robot skill, what it can ask an arm to do, and how to test it.",
      },
      {
        slug: "skill-yaml",
        file: "docs/skill-yaml.md",
        summary: "All fields of the file that says what a robot skill needs, with examples.",
      },
      {
        slug: "learned-skills",
        file: "docs/learned-skills.md",
        summary: "Show an arm what to do, and train a neural network on it. Untested on hardware.",
      },
      {
        slug: "share-a-skill",
        file: "docs/share-a-skill.md",
        summary: "Put a robot skill online for others, and send in how often one worked. Nobody has done it for real yet.",
      },
    ],
  },
  {
    name: "Arms",
    guides: [
      {
        slug: "safety",
        file: "SAFETY.md",
        summary: "Read this before a real arm moves. What ropaca limits, and what it can't do for you.",
      },
      {
        slug: "add-your-arm",
        file: "docs/add-your-arm.md",
        summary: "Describe an arm to ropaca, and share it with others who have built the same one. Untested on hardware.",
      },
      {
        slug: "profile-yaml",
        file: "docs/profile-yaml.md",
        summary: "All fields of the file that describes an arm, with examples.",
      },
      {
        slug: "wiring",
        file: "docs/wiring.md",
        summary: "Connect hobby servos to an ESP32 board and to their own power. Untested on hardware.",
      },
      {
        slug: "hardware-checklist-homemade",
        file: "docs/hardware-checklist-homemade.md",
        summary: "Small steps for the first time that a homemade arm moves. Untested on hardware.",
      },
      {
        slug: "hardware-checklist-so101",
        file: "docs/hardware-checklist-so101.md",
        summary: "Small steps for the first time that a real SO-101 moves. Untested on hardware.",
      },
    ],
  },
  {
    name: "Other programs",
    guides: [
      {
        slug: "ros",
        file: "ros/README.md",
        summary: "Move an arm in ROS 2 with ropaca, or let ROS and MoveIt move an arm of ropaca's. Untested on hardware.",
      },
      {
        slug: "lerobot",
        file: "lerobot_robot_ropaca/README.md",
        summary: "Let LeRobot's own programs move an arm of ropaca's. Untested on hardware.",
      },
    ],
  },
  {
    name: "Help",
    guides: [
      {
        slug: "troubleshooting",
        file: "docs/troubleshooting.md",
        summary: "What usually helps with installing, the browser, cameras, cables, arms and results.",
      },
    ],
  },
];

export const guides = groups.flatMap((group) => group.guides);
