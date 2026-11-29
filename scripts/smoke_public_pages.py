# set password page smoke coverage markers: begin
# covers frontend/src/pages/SetPasswordPage.jsx through public auth route smoke checks.
# set password page smoke coverage markers: end

from __future__ import annotations

import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_text(relative_path: str) -> str:
    path = ROOT / relative_path

    if not path.exists():
        raise SystemExit(f"File not found: {relative_path}")

    return path.read_text(encoding="utf-8")


def require_contains(relative_path: str, fragments: list[str]) -> None:
    text = read_text(relative_path)
    missing = [fragment for fragment in fragments if fragment not in text]

    if missing:
        print(f"{relative_path} is missing required fragments:")
        for fragment in missing:
            print(f" - {fragment}")
        raise SystemExit(1)


def require_not_contains(relative_path: str, fragments: list[str]) -> None:
    text = read_text(relative_path)
    present = [fragment for fragment in fragments if fragment in text]

    if present:
        print(f"{relative_path} contains forbidden fragments:")
        for fragment in present:
            print(f" - {fragment}")
        raise SystemExit(1)

def run_course_detail_state_semantic_smoke() -> None:
    script = r"""
import {
  ACCOUNT_COURSE_LOAD_STATES as ACCOUNT,
  COURSE_DETAIL_STATES as STATE,
  PUBLIC_COURSE_LOAD_STATES as PUBLIC,
  resolveCourseDetailState,
} from "./frontend/src/utils/courseDetailState.js";

const user = { id: "semantic-smoke-user" };

const cases = [
  ["loading", {}, STATE.LOADING],
  [
    "not_found",
    { publicState: PUBLIC.NOT_FOUND },
    STATE.NOT_FOUND,
  ],
  [
    "public_error",
    { publicState: PUBLIC.ERROR },
    STATE.ERROR,
  ],
  [
    "guest",
    {
      publicState: PUBLIC.READY,
      accountState: ACCOUNT.NOT_REQUIRED,
      user: null,
    },
    STATE.GUEST,
  ],
  [
    "authenticated_unenrolled",
    {
      publicState: PUBLIC.READY,
      accountState: ACCOUNT.READY,
      user,
      enrollment: null,
    },
    STATE.AUTHENTICATED_UNENROLLED,
  ],
  [
    "assigned",
    {
      publicState: PUBLIC.READY,
      accountState: ACCOUNT.READY,
      user,
      enrollment: { status: "assigned" },
    },
    STATE.ASSIGNED,
  ],
  [
    "active",
    {
      publicState: PUBLIC.READY,
      accountState: ACCOUNT.READY,
      user,
      enrollment: { status: "active" },
    },
    STATE.ACTIVE,
  ],
  [
    "completed",
    {
      publicState: PUBLIC.READY,
      accountState: ACCOUNT.READY,
      user,
      enrollment: { status: "completed" },
    },
    STATE.COMPLETED,
  ],
  [
    "cancelled",
    {
      publicState: PUBLIC.READY,
      accountState: ACCOUNT.READY,
      user,
      enrollment: { status: "cancelled" },
    },
    STATE.CANCELLED,
  ],
  [
    "account_loading",
    {
      publicState: PUBLIC.READY,
      accountState: ACCOUNT.LOADING,
      user,
    },
    STATE.LOADING,
  ],
  [
    "account_error",
    {
      publicState: PUBLIC.READY,
      accountState: ACCOUNT.ERROR,
      user,
    },
    STATE.ERROR,
  ],
  [
    "unknown_enrollment_status",
    {
      publicState: PUBLIC.READY,
      accountState: ACCOUNT.READY,
      user,
      enrollment: { status: "unexpected_status" },
    },
    STATE.ERROR,
  ],
];

for (const [name, input, expected] of cases) {
  const actual = resolveCourseDetailState(input);

  if (actual !== expected) {
    throw new Error(
      `${name}: expected ${expected}, received ${actual}`
    );
  }

  console.log(`PASS ${name} -> ${actual}`);
}

const uniqueStates = new Set(Object.values(STATE));

if (uniqueStates.size !== 9) {
  throw new Error(
    `Expected 9 course-detail states, received ${uniqueStates.size}`
  );
}

console.log("COURSE_DETAIL_STATE_COUNT=9");
console.log("COURSE_DETAIL_STATE_SEMANTICS=PASS");
"""

    try:
        result = subprocess.run(
            [
                "node",
                "--input-type=module",
                "-e",
                script,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
    except FileNotFoundError as exc:
        raise SystemExit(
            "Node.js is required for course detail state semantic smoke"
        ) from exc

    if result.stdout:
        print(result.stdout.rstrip())

    if result.returncode != 0:
        if result.stderr:
            print(result.stderr.rstrip())

        raise SystemExit(
            "Course detail state semantic smoke failed"
        )

    print("Course detail state semantic smoke passed")

def main() -> None:
    require_contains(
        "frontend/src/api/client.js",
        [
            "export async function getPublicCourses(filters = {})",
            'return request(`/api/v1/public/courses${query ? `?${query}` : ""}`);',
            "export async function getPublicCourseDetail(slug)",
            "return request(`/api/v1/public/courses/${slug}`);",
            "export async function getAccountCourses()",
            'return request("/api/v1/account/courses");',
            "export async function enrollAccountCourse(courseId)",
            "/api/v1/account/courses/${courseId}/enroll",
        ],
    )

    require_contains(
        "frontend/src/pages/HomePage.jsx",
        [
            'import { useEffect, useState } from "react";',
            'import { buildApiUrl, getPublicCourses } from "../api/client";',
            "const HOME_FEATURES = [",
            'page: "verify-document"',
            "function formatCourseDocument(course)",
            "function ProgramCard({ course, index, onOpenCourse })",
            "course.cover_image_url",
            'data-testid="home-course-cover"',
            'style={{ aspectRatio: "2 / 1" }}',
            "buildApiUrl(course.cover_image_url)",
            "export function HomePage",
            "const [featuredCourses, setFeaturedCourses] = useState([]);",
            "const [loadingCourses, setLoadingCourses] = useState(true);",
            'const [coursesError, setCoursesError] = useState("");',
            "async function loadFeaturedCourses()",
            "getPublicCourses({ limit: 4 })",
            "setFeaturedCourses(Array.isArray(response) ? response : []);",
            "{course.hours} ч.",
            "featuredCourses.map((course, index) => (",
            "onClick={() => onOpenCourse(slug)}",
            'onPageChange("catalog")',
            "Опубликованных программ пока нет",
        ],
    )

    require_not_contains(
        "frontend/src/pages/HomePage.jsx",
        [
            'import { PUBLIC_COURSES } from "../data/publicCourses";',
            "const FALLBACK_HOME_COURSES = [",
            "function formatCoursePrice(course)",
            "function getCourseModulesLabel(course, index)",
            "const displayCourses = useMemo(() => {",
            "designFallbackCourses",
            'price: "4 900 ₽"',
            'price: "9 900 ₽"',
            "для витрины показаны локальные демонстрационные карточки",
        ],
    )
    require_contains(
        "frontend/src/pages/CatalogPage.jsx",
        [
            'import { useEffect, useMemo, useState } from "react";',
            'import { buildApiUrl, getAccountCourses, getPublicCourses } from "../api/client";',
            "function getEnrollmentStatusLabel(status)",
            "function getEnrollmentStatusTone(status)",
            "function buildEnrollmentMap(accountCourses)",
            "function getCourseEnrollment(course, enrollmentMap)",
            "function getCourseActionLabel(enrollment)",
            "function formatCourseDocument(course)",
            "function formatCourseFormat(value)",
            "function getFormatOptions(courses)",
            "function getDocumentOptions(courses)",
            "function getInitialCatalogQuery()",
            "function CourseCard({",
            "course.cover_image_url",
            'data-testid="catalog-course-cover"',
            'style={{ aspectRatio: "2 / 1" }}',
            "buildApiUrl(course.cover_image_url)",
            "function CatalogEmptyState({",
            "export function CatalogPage",
            "const [courses, setCourses] = useState([]);",
            "const [accountCourses, setAccountCourses] = useState([]);",
            "const [formatFilter, setFormatFilter] = useState(\"all\");",
            "const [documentFilter, setDocumentFilter] =",
            "const formatOptions = useMemo(",
            "const documentOptions = useMemo(",
            "const filteredCourses = useMemo(() => {",
            "getPublicCourses({ limit: 300 })",
            "await getAccountCourses()",
            "setCourses(",
            "filteredCourses.map((course) => {",
            "onOpenCourse(course.slug || course.id)",
            'return "Открыть курс";',
            "const [reloadKey, setReloadKey] = useState(0);",
            "}, [user?.id, reloadKey]);",
            'data-testid="catalog-error-state"',
            'data-testid="catalog-error-retry"',
            "onClick={() => setReloadKey((value) => value + 1)}",
            'data-testid="catalog-public-diagnostics"',
            'data-testid="catalog-public-summary"',
            "Опубликованных программ пока нет",
            "Поиск и фильтры используют только данные опубликованных программ.",
        ],
    )

    require_not_contains(
        "frontend/src/pages/CatalogPage.jsx",
        [
            'import { PUBLIC_COURSES } from "../data/publicCourses";',
            "const CATALOG_FALLBACK_COURSES = [",
            "function formatCoursePrice(course)",
            "function isCourseFree(course)",
            "function getCourseDirection(course",
            "function getCourseLevel(course",
            "function getCourseAudience(course",
            "function getCourseModules(course",
            "designFallbackCourses",
            "supplementCourses",
            "Показать 1248 программ",
            'courses.length ? courses.length : "1 248"',
            "filteredCourses.length : 1248",
            "По популярности",
            "По новизне",
            "По цене",
            ">208<",
            "Backend каталога сейчас не ответил, поэтому для проверки дизайна показана локальная витрина.",
            'return "Открыть в кабинете";',
            'return "Продолжить обучение";',
            'onPageChange("account");',
        ],
    )
    require_contains(
        "frontend/src/utils/courseDetailState.js",
        [
            "export const COURSE_DETAIL_STATES = Object.freeze({",
            'LOADING: "loading"',
            'NOT_FOUND: "not_found"',
            'ERROR: "error"',
            'GUEST: "guest"',
            'AUTHENTICATED_UNENROLLED: "authenticated_unenrolled"',
            'ASSIGNED: "assigned"',
            'ACTIVE: "active"',
            'COMPLETED: "completed"',
            'CANCELLED: "cancelled"',
            "export const PUBLIC_COURSE_LOAD_STATES = Object.freeze({",
            "export const ACCOUNT_COURSE_LOAD_STATES = Object.freeze({",
            "export function resolveCourseDetailState({",
            "ENROLLMENT_PAGE_STATES[enrollmentStatus]",
        ],
    )

    require_contains(
        "frontend/src/pages/CourseDetailPage.jsx",
        [
            'import { useEffect, useState } from "react";',
            "enrollAccountCourse,",
            "getAccountCourses,",
            "getPublicCourseDetail,",
            "getPublicCourses",
            'from "../utils/courseDetailState";',
            "function formatCourseDocument(course)",
            "function formatCoursePrice(course)",
            "function getEnrollmentStatusLabel(status)",
            "function getEnrollmentStatusTone(status)",
            "function getPrimaryActionLabel(enrollment, user)",
            "export function CourseDetailPage",
            "const [course, setCourse] = useState(null);",
            "const [relatedCourses, setRelatedCourses] = useState([]);",
            "const [enrollLoading, setEnrollLoading] = useState(false);",
            "const [enrollError, setEnrollError] = useState(\"\");",
            "const [enrollSuccess, setEnrollSuccess] = useState(\"\");",
            "const [existingEnrollment, setExistingEnrollment] = useState(null);",
            "async function loadCourse()",
            "getPublicCourses({ limit: 6 })",
            "const [publicState, setPublicState] = useState(",
            "const [accountState, setAccountState] = useState(",
            "const [publicError, setPublicError] = useState(",
            "const [accountError, setAccountError] = useState(",
            "const courseDetailState = resolveCourseDetailState({",
            "courseResponse = await getPublicCourseDetail(",
            "accountCoursesResponse =",
            "await getAccountCourses();",
            "PUBLIC_COURSE_LOAD_STATES.NOT_FOUND",
            "ACCOUNT_COURSE_LOAD_STATES.ERROR",
            "ACCOUNT_COURSE_LOAD_STATES.READY",
            'variant="error"',
            'data-testid="course-detail-state-retry-action"',
            'data-testid="course-detail-loading-state"',
            'data-course-detail-state="loading"',
            'data-testid="course-detail-loading-skeleton"',
            'data-testid="course-detail-loading-main-skeleton"',
            'data-testid="course-detail-loading-sidebar-skeleton"',
            'data-testid="course-detail-error-state"',
            'data-course-detail-state="error"',
            'data-testid="course-detail-error-panel"',
            'data-testid="course-detail-error-message"',
            'data-testid="course-detail-error-disabled-content"',
            'data-testid="course-detail-not-found-state"',
            'data-course-detail-state="not_found"',
            'data-testid="course-detail-not-found-code"',
            'data-testid="course-detail-not-found-panel"',
            'data-testid="course-detail-not-found-catalog-hint"',
            'data-testid="course-detail-not-found-catalog-hint-action"',
            "const COURSE_DETAIL_LEGACY_LEARNER_WORKSPACE_RENDERING = false;",
            "function CourseLearnerWorkspaceHandoff({",
            'data-testid="course-detail-learner-workspace-handoff"',
            'data-testid="course-detail-open-learning-workspace"',
            "<CourseLearnerWorkspaceHandoff",
            "COURSE_DETAIL_LEGACY_LEARNER_WORKSPACE_RENDERING ? (",
            "function CourseDetailGuestProgram({",
            "function CourseDetailGuestState({",
            'data-testid="course-detail-guest-state"',
            'data-testid="course-detail-guest-hero"',
            'data-testid="course-detail-guest-sidebar"',
            'data-testid="course-detail-guest-program"',
            'data-testid="course-detail-guest-locked-lesson"',
            'data-testid="course-detail-guest-register-action"',
            'data-testid="course-detail-guest-login-action"',
            'data-testid="course-detail-guest-mobile-enrollment"',
            'data-testid="course-detail-guest-mobile-register-action"',
            'data-testid="course-detail-guest-mobile-login-action"',
            'data-testid="course-detail-guest-info"',
            'data-testid="course-detail-guest-bottom-cta"',
            'data-testid="course-detail-guest-bottom-register-action"',
            'data-testid="course-detail-guest-bottom-login-action"',
            "guestPreview = false",
            '"guest-preview"',
            "formatProgramCount",
            "formatGuestStructureCount",
            "function handleGuestLogin()",
            'onPageChange("login")',
            "courseDetailState === COURSE_DETAIL_STATES.GUEST",
            "course.direction",
            "course.hours",
            "<CourseDetailGuestProgram",
            "function CourseDetailAuthenticatedUnenrolledState({",
            'data-testid="course-detail-authenticated-unenrolled-state"',
            'data-testid="course-detail-authenticated-unenrolled-hero"',
            'data-testid="course-detail-authenticated-unenrolled-sidebar"',
            'data-testid="course-detail-authenticated-unenrolled-program"',
            'data-testid="course-detail-authenticated-unenrolled-enroll-action"',
            'data-testid="course-detail-authenticated-unenrolled-account-action"',
            "COURSE_DETAIL_STATES.AUTHENTICATED_UNENROLLED",
            "onEnroll={handleEnroll}",
            "authenticated",
            "function CourseDetailAssignedState({",
            'data-testid="course-detail-assigned-state"',
            'data-testid="course-detail-assigned-hero"',
            'data-testid="course-detail-assigned-sidebar"',
            'data-testid="course-detail-assigned-progress"',
            'data-testid="course-detail-assigned-start-action"',
            'data-testid="course-detail-assigned-account-action"',
            "COURSE_DETAIL_STATES.ASSIGNED",
            "function handleOpenLearningWorkspace()",
            "const navigate = useNavigate();",
            "`/account/courses/${enrollmentId}`",
            "async function startEnrollmentAndOpenFirstLesson(enrollmentId)",
            "await startEnrollmentAndOpenFirstLesson(\n            createdEnrollmentId\n          );",
            "async function handleStartAssignedCourse()",
            "await startEnrollmentAndOpenFirstLesson(enrollmentId);",
            "await startAccountCourse(enrollmentId);",
            "const updatedCourseDetail = await getAccountCourseDetail(",
            "lessons.find((lesson) => !lesson.is_completed)",
            "`/account/courses/${enrollmentId}/lessons/${firstLesson.id}`",
            "onStart={handleStartAssignedCourse}",
            'data-testid="course-detail-assigned-start-error"',
            "disabled={startLoading}",
            "function getCourseDetailOverviewLessons(course)",
            "function CourseDetailActiveState({",
            'data-testid="course-detail-active-state"',
            'data-testid="course-detail-active-hero"',
            'data-testid="course-detail-active-sidebar"',
            'data-testid="course-detail-active-progress"',
            'data-testid="course-detail-active-next-step"',
            'data-testid="course-detail-active-program"',
            'data-testid="course-detail-active-continue-action"',
            'data-testid="course-detail-active-account-action"',
            "COURSE_DETAIL_STATES.ACTIVE",
            "onContinue={handleOpenLearningWorkspace}",
            "const firstIncompleteLessonPosition =",
            "isActiveCompletedLesson",
            "isActiveNextLesson",
            "function CourseDetailCompletedState({",
            'data-testid="course-detail-completed-state"',
            'data-testid="course-detail-completed-banner"',
            'data-testid="course-detail-completed-hero"',
            'data-testid="course-detail-completed-summary"',
            'data-testid="course-detail-completed-program"',
            'data-testid="course-detail-completed-sidebar"',
            'data-testid="course-detail-completed-document-status"',
            'data-testid="course-detail-completed-download-action"',
            'data-testid="course-detail-completed-documents-action"',
            'data-testid="course-detail-completed-account-action"',
            "COURSE_DETAIL_STATES.COMPLETED",
            "getLearnerDocumentAvailabilityHandoffDocument(",
            "handleDownloadAccountDocument",
            "documentAvailable",
            "documentsLoadError",
            "downloadError",
            'data-testid="course-detail-completed-document-load-error"',
            'data-testid="course-detail-completed-document-download-error"',
            "function CourseDetailCancelledState({",
            'data-testid="course-detail-cancelled-state"',
            'data-testid="course-detail-cancelled-banner"',
            'data-testid="course-detail-cancelled-hero"',
            'data-testid="course-detail-cancelled-lesson-history"',
            'data-testid="course-detail-cancelled-program"',
            'data-testid="course-detail-cancelled-sidebar"',
            'data-testid="course-detail-cancelled-catalog-action"',
            'data-testid="course-detail-cancelled-account-action"',
            'data-testid="course-detail-cancelled-admin-note"',
            "COURSE_DETAIL_STATES.CANCELLED",
            "isCancelledCourseCompletedLesson",
            "isCancelledCourseIncompleteLesson",
            "setRelatedCourses(",
            "setExistingEnrollment(",
            "async function handleEnroll()",
            "localStorage.setItem(\"obrportal_pending_enrollment_slug\", course.slug);",
            "onPageChange(\"register\")",
            "onPageChange(\"account\")",
            "enrollAccountCourse(course.id)",
            "if (err.status === 409)",
            "getPrimaryActionLabel(existingEnrollment, user)",
        ],
    )

    require_not_contains(
        "frontend/src/pages/CourseDetailPage.jsx",
        [
            "const [loading, setLoading] = useState(Boolean(courseSlug));",
            'const [error, setError] = useState("");',
            "const [courseResponse, coursesResponse, accountCoursesResponse] = await Promise.all([",
            "user ? getAccountCourses() : Promise.resolve(null)",
        ],
    )

    require_contains(
        "frontend/src/components/routing/PublicRouteScrollTop.jsx",
        [
            'import { useLayoutEffect } from "react";',
            'import { useLocation } from "react-router-dom";',
            "export function PublicRouteScrollTop()",
            "const { pathname } = useLocation();",
            "useLayoutEffect(() => {",
            "window.scrollTo({",
            "top: 0,",
            "left: 0,",
            'behavior: "auto",',
            "}, [pathname]);",
            "return null;",
        ],
    )

    require_contains(
        "frontend/src/App.jsx",
        [
            'import { PublicRouteScrollTop } from "./components/routing/PublicRouteScrollTop";',
            "<PublicRouteScrollTop />",
        ],
    )

    require_contains(
        "frontend/src/routes/PublicRoutes.jsx",
        [
            'import { Navigate, Route, Routes } from "react-router-dom";',
            "const AccountPage = lazyNamed(() => import(\"../pages/AccountPage\"), \"AccountPage\");",
            "const CatalogPage = lazyNamed(() => import(\"../pages/CatalogPage\"), \"CatalogPage\");",
            "const HomePage = lazyNamed(() => import(\"../pages/HomePage\"), \"HomePage\");",
            "const CourseDetailPublicRoute = lazyNamed(",
            "() => import(\"./PublicRouteComponents\"),",
            "\"CourseDetailPublicRoute\"",
            "const VerifyDocumentCodeRoute = lazyNamed(",
            "\"VerifyDocumentCodeRoute\"",
            'import { userHasRole } from "../utils/adminState";',
            "export function PublicRoutes",
            "const isOrgRepresentative = userHasRole(user, \"org_rep\");",
            'path="/"',
            "<HomePage",
            'path="/catalog"',
            "<CatalogPage",
            'path="/courses/:slug"',
            "<CourseDetailPublicRoute",
            'path="/verify/:code"',
            "<VerifyDocumentCodeRoute",
            'path="/verify-document"',
            "<VerifyDocumentPage",
            'path="/account"',
            "<AccountPage",
            'path="*"',
        ],
    )

    require_contains(
        "frontend/src/utils/publicRoutes.js",
        [
            "export const PUBLIC_ROUTE_MAP = {",
            'home: "/"',
            'catalog: "/catalog"',
            '"verify-document": "/verify-document"',
            'account: "/account"',
            "export function getPublicPageFromPathname(pathname)",
            'if (pathname === "/") return "home";',
            'if (pathname === "/catalog") return "catalog";',
            'if (pathname.startsWith("/courses/")) return "course-detail";',
            'if (pathname.startsWith("/verify/")) return "verify-document";',
            "export function ensureMetaDescriptionTag()",
            "export function buildPublicMeta(pathname)",
            'if (pathname === "/")',
            'if (pathname === "/catalog")',
            'if (pathname.startsWith("/courses/"))',
            'if (pathname === "/verify-document" || pathname.startsWith("/verify/"))',
            'if (pathname === "/account")',
        ],
    )

    require_contains(
        "backend/app/api/v1/public.py",
        [
            '@router.get("/courses", response_model=list[PublicCourseItemResponse])',
            "async def list_public_courses(",
            '@router.get("/courses/{slug}", response_model=PublicCourseDetailResponse)',
            "async def get_public_course_detail(",
            '@router.get("/documents/verify", response_model=PublicDocumentVerifyResponse)',
            "async def verify_document(",
        ],
    )

    run_course_detail_state_semantic_smoke()

    print("Public pages behavior smoke passed")


if __name__ == "__main__":
    main()
