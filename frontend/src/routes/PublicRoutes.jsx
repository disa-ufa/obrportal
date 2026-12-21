import { useLocation as useCompetitionRouteLocation } from "react-router-dom";
import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";

import { getAdminPathForPage } from "../utils/adminRoutes";
import { userHasRole } from "../utils/adminState";
import { competitionCabinetAfterLogin } from "../utils/competitionAuthIntent";

function lazyNamed(loader, exportName) {
  return lazy(() =>
    loader().then((module) => ({
      default: module[exportName],
    }))
  );
}

const DistantTeacherModule = lazyNamed(
  () => import("../pages/DistantTeacherModule"),
  "DistantTeacherModule"
);

const AccountPage = lazyNamed(() => import("../pages/AccountPage"), "AccountPage");
const LearnerCoursePage = lazyNamed(
  () => import("../pages/LearnerCoursePage"),
  "LearnerCoursePage"
);
const AuthPage = lazyNamed(() => import("../pages/AuthPage"), "AuthPage");
const CompetitionLoginPage = lazyNamed(
  () => import("../pages/CompetitionLoginPage"),
  "CompetitionLoginPage"
);
const ForgotPasswordPage = lazyNamed(() => import("../pages/ForgotPasswordPage"), "ForgotPasswordPage");
const CatalogPage = lazyNamed(() => import("../pages/CatalogPage"), "CatalogPage");
const ContactsPage = lazyNamed(() => import("../pages/ContactsPage"), "ContactsPage");
const FaqPage = lazyNamed(() => import("../pages/FaqPage"), "FaqPage");
const HomePage = lazyNamed(() => import("../pages/HomePage"), "HomePage");
const NotFoundPage = lazyNamed(() => import("../pages/NotFoundPage"), "NotFoundPage");
const OfferPage = lazyNamed(() => import("../pages/OfferPage"), "OfferPage");
const OrganizationInfoPage = lazyNamed(() => import("../pages/OrganizationInfoPage"), "OrganizationInfoPage");
const OrganizationCabinetPage = lazyNamed(() => import("../pages/OrganizationCabinetPage"), "OrganizationCabinetPage");
const MinistryCabinetPage = lazyNamed(() => import("../pages/MinistryCabinetPage"), "MinistryCabinetPage");
const PrivacyPage = lazyNamed(() => import("../pages/PrivacyPage"), "PrivacyPage");
const RegisterPage = lazyNamed(() => import("../pages/RegisterPage"), "RegisterPage");
const CompetitionRegisterPage = lazyNamed(
  () => import("../pages/CompetitionRegisterPage"),
  "CompetitionRegisterPage"
);
const SetPasswordPage = lazyNamed(() => import("../pages/SetPasswordPage"), "SetPasswordPage");
const CompetitionSetPasswordPage = lazyNamed(() => import("../pages/CompetitionSetPasswordPage"), "CompetitionSetPasswordPage");

const CompetitionForgotPasswordPage = lazyNamed(
  () => import("../pages/CompetitionRecoveryPage"),
  "CompetitionForgotPasswordPage"
);

const CompetitionResetPasswordPage = lazyNamed(
  () => import("../pages/CompetitionRecoveryPage"),
  "CompetitionResetPasswordPage"
);
const ResetPasswordPage = lazyNamed(() => import("../pages/ResetPasswordPage"), "ResetPasswordPage");
const VerifyDocumentPage = lazyNamed(() => import("../pages/VerifyDocumentPage"), "VerifyDocumentPage");
const CourseDetailPublicRoute = lazyNamed(
  () => import("./PublicRouteComponents"),
  "CourseDetailPublicRoute"
);
const VerifyDocumentCodeRoute = lazyNamed(
  () => import("./PublicRouteComponents"),
  "VerifyDocumentCodeRoute"
);

function PublicRouteLoadingFallback() {
  return (
    <div
      data-testid="public-route-loading-state"
      className="rounded-3xl bg-white p-6 text-sm text-slate-600 shadow-sm ring-1 ring-slate-200"
    >
      Загружаем страницу...
    </div>
  );
}

export function PublicRoutes({
  email,
  password,
  error,
  authLoading,
  initializingAuth,
  user,
  isAdmin,
  publicRegistrationEnabled,
  publicRegistrationLoading,
  setEmail,
  setPassword,
  handleLogin,
  handleLogout,
  handleRegister,
  handleNavigatePublicPage,
  handleOpenPublicCourse,
}) {
  const competitionRouteLocation = useCompetitionRouteLocation();
  const contestQuery = new URLSearchParams(competitionRouteLocation.search);
  const contestSources = contestQuery.getAll("source");
  const contestReturns = contestQuery.getAll("returnTo");

  const legacyCompetitionLogin =
    contestSources.length === 1 &&
    contestSources[0] === "distant-teacher" &&
    contestReturns.length === 1 &&
    [
      "/distant-teacher",
      "/distant-teacher/",
      "/distant-teacher/participant",
      "/distant-teacher/expert",
      "/distant-teacher/committee",
      "/distant-teacher/settings",
    ].includes(contestReturns[0]);

  const isOrgRepresentative = userHasRole(user, "org_rep");
  const isMinistryAdmin = userHasRole(user, "ministry_admin");
  const authenticatedEntryPath = isAdmin
    ? getAdminPathForPage("dashboard")
    : isOrgRepresentative
      ? "/organization"
      : isMinistryAdmin
        ? "/ministry"
        : "/account";

  const learnerCourseElement = initializingAuth ? (
    <PublicRouteLoadingFallback />
  ) : user ? (
    isAdmin ? (
      <Navigate to={getAdminPathForPage("dashboard")} replace />
    ) : isOrgRepresentative ? (
      <Navigate to="/organization" replace />
    ) : isMinistryAdmin ? (
      <Navigate to="/ministry" replace />
    ) : (
      <LearnerCoursePage accountUser={user} />
    )
  ) : (
    <Navigate to="/login" replace />
  );

  return (
    <Suspense fallback={<PublicRouteLoadingFallback />}>
      <Routes>
        <Route
          path="/"
          element={
            <HomePage
              onPageChange={handleNavigatePublicPage}
              onOpenCourse={handleOpenPublicCourse}
            />
          }
        />
        <Route
          path="/catalog"
          element={
            <CatalogPage
              onPageChange={handleNavigatePublicPage}
              onOpenCourse={handleOpenPublicCourse}
              user={user}
            />
          }
        />
        <Route
          path="/programs"
          element={
            <CatalogPage
              onPageChange={handleNavigatePublicPage}
              onOpenCourse={handleOpenPublicCourse}
              user={user}
            />
          }
        />
        <Route
          path="/courses/:slug"
          element={
            <CourseDetailPublicRoute
              onPageChange={handleNavigatePublicPage}
              onOpenCourse={handleOpenPublicCourse}
              user={user}
            />
          }
        />
        <Route
          path="/organization-info"
          element={<OrganizationInfoPage onPageChange={handleNavigatePublicPage} />}
        />
        <Route
          path="/organization"
          element={
            user ? (
              isAdmin ? (
                <Navigate to={getAdminPathForPage("dashboard")} replace />
              ) : isOrgRepresentative ? (
                <OrganizationCabinetPage
                  user={user}
                  onPageChange={handleNavigatePublicPage}
                  onLogout={handleLogout}
                />
              ) : (
                <Navigate to="/account" replace />
              )
            ) : (
              <Navigate to="/login" replace />
            )
          }
        />
        <Route
          path="/ministry"
          element={
            user ? (
              isAdmin ? (
                <Navigate to={getAdminPathForPage("dashboard")} replace />
              ) : isOrgRepresentative ? (
                <Navigate to="/organization" replace />
              ) : isMinistryAdmin ? (
                <MinistryCabinetPage
                  user={user}
                  onLogout={handleLogout}
                />
              ) : (
                <Navigate to="/account" replace />
              )
            ) : (
              <Navigate to="/login" replace />
            )
          }
        />
        <Route
          path="/verify/:code"
          element={<VerifyDocumentCodeRoute onPageChange={handleNavigatePublicPage} />}
        />
        <Route
          path="/verify-document"
          element={<VerifyDocumentPage onPageChange={handleNavigatePublicPage} />}
        />
        <Route
          path="/contacts"
          element={<ContactsPage onPageChange={handleNavigatePublicPage} />}
        />
        <Route
          path="/faq"
          element={<FaqPage onPageChange={handleNavigatePublicPage} />}
        />
        <Route
          path="/privacy"
          element={<PrivacyPage onPageChange={handleNavigatePublicPage} />}
        />
        <Route
          path="/offer"
          element={<OfferPage onPageChange={handleNavigatePublicPage} />}
        />
        <Route
          path="/login"
          element={
            legacyCompetitionLogin ? (
              <Navigate to="/distant-teacher/login" replace />
            ) : initializingAuth ? (
              <PublicRouteLoadingFallback />
            ) : user ? (
              <Navigate to={authenticatedEntryPath} replace />
            ) : (
              <AuthPage
                email={email}
                password={password}
                loading={authLoading}
                error={error}
                user={user}
                publicRegistrationEnabled={publicRegistrationEnabled}
                publicRegistrationLoading={publicRegistrationLoading}
                onEmailChange={setEmail}
                onPasswordChange={setPassword}
                onLogin={handleLogin}
                onLogout={handleLogout}
                onPageChange={handleNavigatePublicPage}
              />
            )
          }
        />
        <Route
          path="/forgot-password"
          element={
            <ForgotPasswordPage
              onPageChange={handleNavigatePublicPage}
            />
          }
        />
        <Route
          path="/register"
          element={
            legacyCompetitionLogin ? (
              <Navigate to="/distant-teacher/register" replace />
            ) : initializingAuth ? (
              <PublicRouteLoadingFallback />
            ) : user ? (
              <Navigate to={authenticatedEntryPath} replace />
            ) : publicRegistrationLoading ? (
              <PublicRouteLoadingFallback />
            ) : publicRegistrationEnabled ? (
              <RegisterPage
                onPageChange={handleNavigatePublicPage}
                onRegister={handleRegister}
                loading={authLoading}
                error={error}
              />
            ) : (
              <Navigate to="/login" replace />
            )
          }
        />
        <Route
          path="/set-password"
          element={<SetPasswordPage onPageChange={handleNavigatePublicPage} />}
        />
        <Route
          path="/reset-password"
          element={
            <ResetPasswordPage
              onPageChange={handleNavigatePublicPage}
            />
          }
        />
        <Route
          path="/account/courses/:enrollmentId"
          element={learnerCourseElement}
        />
        <Route
          path="/account/courses/:enrollmentId/lessons/:lessonId"
          element={learnerCourseElement}
        />
        <Route
          path="/account"
          element={
            user ? (
              isAdmin ? (
                <Navigate to={getAdminPathForPage("dashboard")} replace />
              ) : isOrgRepresentative ? (
                <Navigate to="/organization" replace />
              ) : isMinistryAdmin ? (
                <Navigate to="/ministry" replace />
              ) : (
                <AccountPage
                  user={user}
                  onPageChange={handleNavigatePublicPage}
                  onLogout={handleLogout}
                  onOpenCourse={handleOpenPublicCourse}
                />
              )
            ) : (
              <Navigate to="/login" replace />
            )
          }
        />
        <Route
          path="/distant-teacher/forgot-password"
          element={
            initializingAuth ? (
              <PublicRouteLoadingFallback />
            ) : (
              <CompetitionForgotPasswordPage user={user} />
            )
          }
        />

        <Route
          path="/distant-teacher/reset-password"
          element={
            initializingAuth ? (
              <PublicRouteLoadingFallback />
            ) : (
              <CompetitionResetPasswordPage user={user} />
            )
          }
        />

        <Route
          path="/distant-teacher/set-password"
          element={
            initializingAuth ? (
              <PublicRouteLoadingFallback />
            ) : (
              <CompetitionSetPasswordPage user={user} />
            )
          }
        />
        <Route
          path="/distant-teacher/register"
          element={
            initializingAuth ? (
              <PublicRouteLoadingFallback />
            ) : (
              <CompetitionRegisterPage user={user} />
            )
          }
        />
        <Route
          path="/distant-teacher/login"
          element={
            initializingAuth ? (
              <PublicRouteLoadingFallback />
            ) : user ? (
              <Navigate to={competitionCabinetAfterLogin(user)} replace />
            ) : (
              <CompetitionLoginPage
                email={email}
                password={password}
                loading={authLoading}
                error={error}
                onEmailChange={setEmail}
                onPasswordChange={setPassword}
                onLogin={handleLogin}
              />
            )
          }
        />
        <Route
          path="/distant-teacher/*"
          element={
            <DistantTeacherModule
              user={user}
              isAdmin={isAdmin}
              initializingAuth={initializingAuth}
            />
          }
        />
        <Route path="*" element={<NotFoundPage onPageChange={handleNavigatePublicPage} />} />
      </Routes>
    </Suspense>
  );
}
